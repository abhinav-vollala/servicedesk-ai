"""Repeatable evaluation of retrieval, answers, citations and classification.

    python -m eval.run                         # lexical + semantic embedders, prints a report
    python -m eval.run --embedder lexical      # one embedder only
    python -m eval.run --markdown ../docs/EVALUATION.md --json eval/results/latest.json

It builds a throw-away in-memory database, ingests eval/corpus/ through the SAME ingestion code the
app uses (real PDF extraction, chunking, embedding), then asks every question in dataset.json
through the SAME `answer_question` pipeline the chat endpoint calls. Nothing is mocked.
"""
import argparse
import json
import statistics
import tempfile
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401  (registers tables)
from app.ai.classifier import classify
from app.ai.ingestion import ingest_document
from app.ai.rag import answer_question, audiences_for, retrieve
from app.ai.stack import AiStack, AiUnavailable, build_local_stack
from app.config import get_settings
from app.database import Base, enable_sqlite_foreign_keys
from app.models import KbChunk, User
from app.security import hash_password
from eval import metrics as m

HERE = Path(__file__).parent
CORPUS = HERE / "corpus"
TOP_K = 5


def load(name: str):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def make_environment(stack: AiStack):
    """A fresh in-memory database with users, the corpus ingested, and a temp upload folder."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    enable_sqlite_foreign_keys(engine)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    pw = hash_password("eval-only-password")
    users = {
        role: User(email=f"{role}@eval.local", full_name=role.title(), password_hash=pw, role=role)
        for role in ("admin", "agent", "employee")
    }
    db.add_all(users.values())
    db.commit()
    get_settings().uploads_dir = tempfile.mkdtemp(prefix="eval-uploads-")
    for path in sorted(CORPUS.iterdir()):
        audience = "staff" if path.name.startswith("staff_") else "all"
        ingest_document(db, stack, users["admin"], path.name, path.read_bytes(), audience)
    return db, users


def evaluate_rag(stack: AiStack, dataset: str = "dataset.json") -> dict:
    data = load(dataset)
    db, users = make_environment(stack)
    employee, agent = users["employee"], users["agent"]
    chunk_text = {c.id: c for c in db.scalars(select(KbChunk)).all()}

    ranks, scores_answerable, scores_unanswerable, latencies = [], [], [], []
    answered = fact_ok = 0
    cit_precisions, cit_recalls, faith_scores = [], [], []
    cit_total = cit_valid = 0
    answerable_rows = []
    staff_leaks = 0

    for item in data["answerable"]:
        started = time.perf_counter()
        passages = retrieve(db, stack, item["question"], audiences_for("employee"), TOP_K)
        result = answer_question(db, stack, employee, item["question"])
        latencies.append((time.perf_counter() - started) * 1000)
        staff_leaks += sum(1 for p in passages if p.audience == "staff")

        rank = m.first_relevant_rank(passages, item["expected_doc"], item["expected_page"])
        ranks.append(rank)
        scores_answerable.append(passages[0].score if passages else 0.0)
        row = {"id": item["id"], "rank": rank, "type": result.type}
        if result.type == "answer":
            answered += 1
            precision, recall = m.citation_precision_recall(result.citations, item["expected_doc"], item["expected_page"])
            cit_precisions.append(precision)
            cit_recalls.append(recall)
            context = " ".join(chunk_text[c.chunk_id].text for c in result.citations)
            faith, unsupported = m.answer_faithfulness(result.points, context)
            faith_scores.append(faith)
            for c in result.citations:  # does each citation really match the stored chunk?
                cit_total += 1
                real = chunk_text.get(c.chunk_id)
                if real and real.document.filename == c.document_name and real.page_number == c.page_number \
                        and " ".join(c.snippet.split()) in " ".join(real.text.split()):
                    cit_valid += 1
            ok = m.facts_satisfied(result.text, item["expected_facts"])
            fact_ok += ok
            row.update(facts_ok=ok, precision=precision, recall=recall, faithfulness=faith)
        else:
            cit_precisions.append(0.0)
            cit_recalls.append(0.0)
            row.update(facts_ok=False, reason=result.reason)
        answerable_rows.append(row)

    refused = 0
    unanswerable_rows = []
    for item in data["unanswerable"]:
        passages = retrieve(db, stack, item["question"], audiences_for("employee"), TOP_K)
        result = answer_question(db, stack, employee, item["question"])
        staff_leaks += sum(1 for p in passages if p.audience == "staff")
        scores_unanswerable.append(passages[0].score if passages else 0.0)
        ok = result.type != "answer"
        refused += ok
        unanswerable_rows.append({
            "id": item["id"], "refused": ok, "top_score": round(scores_unanswerable[-1], 3), "reason": result.reason,
        })

    # Access control. A staff-only fact asked by an employee is unanswerable FOR THAT EMPLOYEE, so the
    # right behaviour is a refusal. A "leak" means staff-only content actually reached the employee.
    acl_employee_refused = acl_staff_answered = 0
    for item in data["access_control"]:
        as_employee = answer_question(db, stack, employee, item["question"])
        as_agent = answer_question(db, stack, agent, item["question"])
        cites_staff_doc = any(c.document_name == item["staff_doc"] for c in as_employee.citations)
        reveals_staff_fact = as_employee.type == "answer" and m.facts_satisfied(as_employee.text, item["expected_facts"])
        staff_leaks += int(cites_staff_doc or reveals_staff_fact)
        acl_employee_refused += as_employee.type != "answer"
        acl_staff_answered += as_agent.type == "answer" and m.facts_satisfied(as_agent.text, item["expected_facts"])

    # Ablation: what does each gate contribute? Run the real pipeline with one gate disabled.
    ablation = []
    for label, variant in (
        ("semantic gate only", replace(stack, min_term_coverage=0.0)),
        ("coverage gate only", replace(stack, min_score=-1.0)),
        ("both gates (default)", stack),
    ):
        kept = sum(answer_question(db, variant, employee, q["question"]).type == "answer" for q in data["answerable"])
        refusals = sum(answer_question(db, variant, employee, q["question"]).type != "answer" for q in data["unanswerable"])
        ablation.append({"config": label, "answerable_answered": kept / len(data["answerable"]), "unanswerable_refused": refusals / len(data["unanswerable"])})

    n_ans, n_un = len(data["answerable"]), len(data["unanswerable"])
    retrieval = m.summarise_retrieval(ranks)

    # Threshold sweep on the top retrieval score: how many answerable questions would still be
    # answered, and how many unanswerable ones would be refused, at each cut-off.
    lo = min(scores_answerable + scores_unanswerable)
    hi = max(scores_answerable + scores_unanswerable)
    step = (hi - lo) / 12
    sweep = []
    for i in range(13):
        t = lo + i * step
        sweep.append({
            "threshold": round(t, 3),
            "answerable_kept": round(sum(s >= t for s in scores_answerable) / n_ans, 3),
            "unanswerable_refused": round(sum(s < t for s in scores_unanswerable) / n_un, 3),
        })

    return {
        "embedder": stack.embedder.name,
        "embedder_kind": stack.embedder.kind,
        "generator": stack.generator.name,
        "thresholds": {"min_score": stack.min_score, "min_term_coverage": stack.min_term_coverage},
        "retrieval": retrieval.__dict__,
        "answers": {
            "answered_rate": answered / n_ans,
            "fact_recall": fact_ok / n_ans,
            "faithfulness": statistics.mean(faith_scores) if faith_scores else 0.0,
        },
        "citations": {
            "precision": statistics.mean(cit_precisions) if cit_precisions else 0.0,
            "recall": statistics.mean(cit_recalls) if cit_recalls else 0.0,
            "validity": cit_valid / cit_total if cit_total else 0.0,
            "total": cit_total,
        },
        "refusal": {"correct_refusals": refused, "of": n_un, "rate": refused / n_un},
        "access_control": {
            "employee_refused": acl_employee_refused, "staff_answered": acl_staff_answered,
            "of": len(data["access_control"]), "staff_content_leaked_to_employee": staff_leaks,
        },
        "ablation": ablation,
        "latency_ms_median": statistics.median(latencies),
        "scores": {
            "answerable_top_score_min": round(min(scores_answerable), 3),
            "answerable_top_score_median": round(statistics.median(scores_answerable), 3),
            "unanswerable_top_score_max": round(max(scores_unanswerable), 3),
            "unanswerable_top_score_median": round(statistics.median(scores_unanswerable), 3),
        },
        "sweep": sweep,
        "answerable_rows": answerable_rows,
        "unanswerable_rows": unanswerable_rows,
        "counts": {"answerable": n_ans, "unanswerable": n_un, "documents": len(list(CORPUS.iterdir()))},
    }


def evaluate_classification() -> dict:
    out = {}
    for label, filename in (("dev", "classification_dev.json"), ("held_out", "classification_heldout.json")):
        items = load(filename)["items"]
        cat_pairs, pri_pairs, errors = [], [], []
        for item in items:
            predicted = classify(item["text"])
            cat_pairs.append((item["category"], predicted.category.value))
            pri_pairs.append((item["priority"], predicted.priority.value))
            if cat_pairs[-1][0] != cat_pairs[-1][1] or pri_pairs[-1][0] != pri_pairs[-1][1]:
                errors.append({
                    "text": item["text"],
                    "expected": f'{item["category"]} / {item["priority"]}',
                    "predicted": f"{predicted.category.value} / {predicted.priority.value}",
                })
        out[label] = {
            "n": len(items),
            "category_accuracy": m.accuracy(cat_pairs),
            "priority_accuracy": m.accuracy(pri_pairs),
            "errors": errors,
        }
    return out


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def rag_table(lines: list, runs: list) -> None:
    lines += [
        "| Metric | " + " | ".join(f"{r['embedder_kind']} (`{r['embedder']}`)" if 'error' not in r else f"{r['embedder_kind']} (not run)" for r in runs) + " |",
        "|---|" + "---|" * len(runs),
    ]

    def row(label, fn):
        cells = [fn(r) if "error" not in r else "n/a" for r in runs]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")

    row("Retrieval hit@1", lambda r: pct(r["retrieval"]["hit_at_1"]))
    row("Retrieval hit@3", lambda r: pct(r["retrieval"]["hit_at_3"]))
    row("Retrieval hit@5", lambda r: pct(r["retrieval"]["hit_at_5"]))
    row("Retrieval MRR", lambda r: f"{r['retrieval']['mrr']:.2f}")
    row("Answered (answerable questions)", lambda r: pct(r["answers"]["answered_rate"]))
    row("Answer correctness (key-fact recall)", lambda r: pct(r["answers"]["fact_recall"]))
    row("Answer faithfulness (heuristic)", lambda r: pct(r["answers"]["faithfulness"]))
    row("Citation precision", lambda r: pct(r["citations"]["precision"]))
    row("Citation recall", lambda r: pct(r["citations"]["recall"]))
    row("Citation validity (matches stored chunk)", lambda r: pct(r["citations"]["validity"]))
    row("Correct refusals (unanswerable)", lambda r: f"{r['refusal']['correct_refusals']}/{r['refusal']['of']}")
    row("Staff-only question: employee correctly refused", lambda r: f"{r['access_control']['employee_refused']}/{r['access_control']['of']}")
    row("Staff-only question: staff correctly answered", lambda r: f"{r['access_control']['staff_answered']}/{r['access_control']['of']}")
    row("Staff-only content leaked to an employee", lambda r: str(r["access_control"]["staff_content_leaked_to_employee"]))
    row("Median latency per question", lambda r: f"{r['latency_ms_median']:.0f} ms")
    row("Thresholds (similarity / term coverage)", lambda r: f"{r['thresholds']['min_score']} / {r['thresholds']['min_term_coverage']}")
    row("Top score, answerable (min / median)", lambda r: f"{r['scores']['answerable_top_score_min']} / {r['scores']['answerable_top_score_median']}")
    row("Top score, unanswerable (median / max)", lambda r: f"{r['scores']['unanswerable_top_score_median']} / {r['scores']['unanswerable_top_score_max']}")


def rag_failures(lines: list, runs: list) -> None:
    for r in runs:
        if "error" in r:
            lines += ["", f"**{r['embedder_kind']} embedder not run:** {r['error']}"]
            continue
        misses = [x for x in r["answerable_rows"] if x["rank"] != 1 or x["type"] != "answer" or not x.get("facts_ok")]
        bad_refusals = [x for x in r["unanswerable_rows"] if not x["refused"]]
        lines += ["", f"### Failures: {r['embedder_kind']}", ""]
        if not misses and not bad_refusals:
            lines.append("None.")
        for x in misses:
            lines.append(f"- `{x['id']}`: rank of expected source = {x['rank']}, response type = {x['type']}, key facts present = {x.get('facts_ok')}")
        for x in bad_refusals:
            lines.append(f"- `{x['id']}` (unanswerable) was **answered** instead of refused (top score {x['top_score']})")
        for x in r["answerable_rows"]:
            if x["type"] != "answer":
                lines.append(f"- `{x['id']}` was refused although answerable (reason: {x.get('reason')})")


def render_markdown(report: dict) -> str:
    runs = report["rag"]
    test_runs = report.get("rag_test") or []
    first = next(r for r in runs if "error" not in r)
    lines = [
        "# Evaluation results",
        "",
        f"_Generated {report['generated']} by `python -m eval.run`. Re-run it to reproduce._",
        "",
        f"Corpus: {first['counts']['documents']} documents (3 PDF, 4 TXT; one is staff-only). "
        f"Two question sets are reported separately: a **development set** "
        f"({first['counts']['answerable']} answerable, {first['counts']['unanswerable']} unanswerable, 2 access-control) "
        "that the retrieval thresholds were calibrated on, and a **held-out test set** "
        + (
            f"({next(r for r in test_runs if 'error' not in r)['counts']['answerable']} answerable, "
            f"{next(r for r in test_runs if 'error' not in r)['counts']['unanswerable']} unanswerable, 2 access-control) "
            if test_runs else "(not run) "
        )
        + "written afterwards and never used for tuning. **The test-set numbers are the honest estimate; the "
        "development-set numbers are optimistic.** See `backend/eval/README.md` for method and limitations.",
        "",
        "## Held-out test set (not used for tuning)",
        "",
    ]
    if test_runs:
        rag_table(lines, test_runs)
        rag_failures(lines, test_runs)
    else:
        lines.append("Not run.")
    lines += ["", "## Development set (thresholds were calibrated here)", ""]
    rag_table(lines, runs)
    rag_failures(lines, runs)

    lines += ["", "## What each gate contributes (ablation)", "",
              "The real pipeline run with one gate switched off. Higher is better in both columns.", ""]
    for r in runs:
        if "error" in r:
            continue
        lines += [f"**{r['embedder_kind']}**", "", "| Configuration | Answerable questions answered | Unanswerable questions refused |", "|---|---|---|"]
        lines += [f"| {a['config']} | {pct(a['answerable_answered'])} | {pct(a['unanswerable_refused'])} |" for a in r["ablation"]]
        lines.append("")
    c = report["classification"]
    if c is None:
        return "\n".join(lines)
    lines += [
        "", "## Classification (rule-based)", "",
        "| Set | Items | Category accuracy | Priority accuracy |", "|---|---|---|---|",
        f"| Development (used to build the rules) | {c['dev']['n']} | {pct(c['dev']['category_accuracy'])} | {pct(c['dev']['priority_accuracy'])} |",
        f"| **Held-out (not used to tune)** | {c['held_out']['n']} | **{pct(c['held_out']['category_accuracy'])}** | **{pct(c['held_out']['priority_accuracy'])}** |",
        "", "Held-out mistakes (expected vs predicted, category / priority):", "",
    ]
    for e in c["held_out"]["errors"]:
        lines.append(f"- \"{e['text']}\": expected {e['expected']}, got {e['predicted']}")
    lines += ["", "## Threshold sweep (top retrieval score)", ""]
    for r in runs:
        if "error" in r:
            continue
        lines += [
            f"**{r['embedder_kind']}**: fraction of answerable questions kept vs unanswerable questions refused at each cut-off.", "",
            "| Threshold | Answerable kept | Unanswerable refused |", "|---|---|---|",
        ]
        lines += [f"| {s['threshold']} | {pct(s['answerable_kept'])} | {pct(s['unanswerable_refused'])} |" for s in r["sweep"]]
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the RAG and classification evaluation")
    parser.add_argument("--embedder", choices=["lexical", "semantic", "both"], default="both")
    parser.add_argument("--min-score", type=float, help="override the chunk similarity threshold")
    parser.add_argument("--min-term-coverage", type=float, help="override the term-coverage threshold")
    parser.add_argument("--skip-classification", action="store_true", help="RAG only (use while calibrating, so the held-out set stays unseen)")
    parser.add_argument("--json", help="write full results as JSON to this path")
    parser.add_argument("--markdown", help="write a Markdown report to this path")
    args = parser.parse_args()

    runs, test_runs = [], []
    for choice in (["lexical", "semantic"] if args.embedder == "both" else [args.embedder]):
        try:
            stack = build_local_stack(choice)
            if args.min_score is not None:
                stack.min_score = args.min_score
            if args.min_term_coverage is not None:
                stack.min_term_coverage = args.min_term_coverage
            runs.append(evaluate_rag(stack))
            test_runs.append(evaluate_rag(stack, "dataset_test.json"))
        except AiUnavailable as exc:
            runs.append({"embedder_kind": choice, "embedder": choice, "error": str(exc)})
            test_runs.append({"embedder_kind": choice, "embedder": choice, "error": str(exc)})
    report = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "rag": runs,
        "rag_test": test_runs,
        "classification": None if args.skip_classification else evaluate_classification(),
    }
    markdown = render_markdown(report)
    print(markdown)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
    if args.markdown:
        Path(args.markdown).write_text(markdown + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
