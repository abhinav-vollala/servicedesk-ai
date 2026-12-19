"""Guards for the hand-written evaluation data.

A typo in a question (a fact that is not in the cited document, a page that does not exist) would show up as a
"failure" of the AI system when it is really a failure of the test data. These tests keep the data honest, and they
enforce the rule that the development and held-out sets stay separate.
"""
import json
from pathlib import Path

import pytest

from app.ai.extraction import extract_pdf

EVAL = Path(__file__).resolve().parents[1] / "eval"
CORPUS = EVAL / "corpus"
SETS = {"dev": "dataset.json", "test": "dataset_test.json"}


def _load(name):
    return json.loads((EVAL / name).read_text(encoding="utf-8"))


def _pages(filename):
    """{page_number or None: lower-cased text} for a corpus document."""
    path = CORPUS / filename
    if path.suffix == ".pdf":
        doc = extract_pdf(path.read_bytes(), 300, 2_000_000)
        return {p.number: p.text.lower() for p in doc.pages}
    return {None: path.read_text(encoding="utf-8").lower()}


def _norm(text):
    return " ".join(text.split())


@pytest.mark.parametrize("which", SETS)
def test_every_answerable_question_points_at_a_real_document_page_and_fact(which):
    for item in _load(SETS[which])["answerable"]:
        pages = _pages(item["expected_doc"])  # raises if the document does not exist
        assert item["expected_page"] in pages, f"{item['id']}: page {item['expected_page']} does not exist"
        text = _norm(pages[item["expected_page"]])
        for group in item["expected_facts"]:
            assert any(_norm(f.lower()) in text for f in group), (
                f"{item['id']}: none of {group} appears on that page, so the question could never pass"
            )


@pytest.mark.parametrize("which", SETS)
def test_access_control_questions_point_at_the_staff_document(which):
    for item in _load(SETS[which])["access_control"]:
        assert item["staff_doc"].startswith("staff_"), "staff documents are the only staff-only ones"
        text = _norm(_pages(item["staff_doc"])[None])
        for group in item["expected_facts"]:
            assert any(_norm(f.lower()) in text for f in group), f"{item['id']}: fact not in {item['staff_doc']}"


@pytest.mark.parametrize("which", SETS)
def test_ids_are_unique_within_a_set(which):
    data = _load(SETS[which])
    ids = [x["id"] for k in ("answerable", "unanswerable", "access_control") for x in data[k]]
    assert len(ids) == len(set(ids))


def test_development_and_test_sets_do_not_share_questions_or_ids():
    def questions(name):
        d = _load(name)
        return {_norm(x["question"].lower()) for k in ("answerable", "unanswerable", "access_control") for x in d[k]}

    def ids(name):
        d = _load(name)
        return {x["id"] for k in ("answerable", "unanswerable", "access_control") for x in d[k]}

    assert questions("dataset.json").isdisjoint(questions("dataset_test.json"))
    assert ids("dataset.json").isdisjoint(ids("dataset_test.json"))


def test_the_test_set_says_it_must_not_be_tuned_against():
    assert "HELD-OUT" in _load("dataset_test.json")["_comment"]
    assert "Nothing may be tuned" in _load("dataset_test.json")["_comment"]


def test_the_test_set_has_enough_questions_to_mean_something():
    d = _load("dataset_test.json")
    assert len(d["answerable"]) >= 20 and len(d["unanswerable"]) >= 8 and len(d["access_control"]) >= 2
