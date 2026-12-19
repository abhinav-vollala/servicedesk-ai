"""Agent Assist: deterministic, local help for support agents. No language model is involved.

Everything here is built from three things only: the ticket's own text, passages retrieved from the
knowledge base (verbatim, cited), and previously resolved tickets (redacted). Consequences:
  * nothing can be "hallucinated": a draft contains the ticket's words, quoted KB text, or fixed templates;
  * ticket text is untrusted, so it is only ever inserted as plain text, never interpreted;
  * INTERNAL NOTES ARE NEVER READ. Summaries, drafts and KB queries use the title, the description and
    public comments only, so an internal remark can never leak into something an employee will read;
  * a reply draft is built from PUBLIC knowledge-base documents only (the requester will read it).
"""
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.chunking import split_sentences
from app.ai.classifier import classify
from app.ai.generation import Citation
from app.ai.rag import CLARIFYING_QUESTIONS, RagResult, answer_question
from app.ai.redact import known_names, redact
from app.ai.stack import AiStack
from app.ai.textutil import content_tokens, normalize_whitespace
from app.ai.vectorstore import from_bytes, to_bytes
from app.enums import Category, Role, Status
from app.models import Ticket, TicketComment, TicketEmbedding, User

CATEGORY_MIN_CONFIDENCE = 0.6  # below this the category suggestion is shown as "not confident"
MAX_SIMILAR_CANDIDATES = 300

# Words that appear in tickets of every kind ("keeps dropping every few minutes", "please help").
# Sharing them says nothing about whether two tickets are the same problem, so they do not count as
# overlap. (Measured: an Outlook password ticket scored 0.63 against a VPN ticket on "every few minutes".)
_GENERIC_WORDS = (
    "every keep keeps ask asks asking minute minutes hour hours day days week weeks time times issue issues "
    "problem problems work works working not cannot unable help please need needs want wants show shows showing "
    "since again still often sometimes sometime user users ticket tickets get gets getting got when after before "
    "while now today yesterday morning lately recently stopped stop start started seems seem trying try tried "
    "happen happens happening something anything everything thing things use using used open opening close new "
    "old one two three few many some lot well properly correctly sudden suddenly"
)
GENERIC_STEMS = frozenset(content_tokens(_GENERIC_WORDS))
MIN_SHARED_DISTINCTIVE = 2
SINGLE_TERM_SCORE_MARGIN = 0.15  # one shared distinctive word is enough only if the score clears min_score by this much
SUMMARY_MAX_CHARS = 420
QUERY_MAX_CHARS = 700


# ---------------------------------------------------------------- inputs (what the AI may read)
def public_comments(ticket: Ticket) -> list[TicketComment]:
    return [c for c in ticket.comments if not c.is_internal]


def ticket_text(ticket: Ticket) -> str:
    """Title + description + public comments. Never internal notes."""
    parts = [ticket.title, ticket.description] + [c.body for c in public_comments(ticket)]
    return "\n".join(p for p in parts if p)


def resolution_text(ticket: Ticket) -> str | None:
    """The stored resolution note; if there is none, ONLY the last public comment written by staff.

    Never an internal note, and never an employee's own comment."""
    if ticket.resolution_note and ticket.resolution_note.strip():
        return ticket.resolution_note.strip()
    staff_public = [c for c in public_comments(ticket) if c.author and c.author.role in (Role.agent, Role.admin)]
    if staff_public:
        return staff_public[-1].body.strip()
    return None


# ---------------------------------------------------------------- summary
def summarise(ticket: Ticket) -> str:
    """Extractive summary: the title, the opening of the description, and the latest public update."""
    sentences = split_sentences(normalize_whitespace(ticket.description))
    opening = ""
    for sentence in sentences:
        if len(opening) + len(sentence) > SUMMARY_MAX_CHARS:
            break
        opening = f"{opening} {sentence}".strip()
    if not opening:
        opening = normalize_whitespace(ticket.description)[:SUMMARY_MAX_CHARS].rstrip() + "…"
    parts = [f"{ticket.title.strip().rstrip('.')}. {opening}"]
    updates = public_comments(ticket)
    if updates:
        latest = normalize_whitespace(updates[-1].body)
        latest = latest if len(latest) <= 200 else latest[:200].rstrip() + "…"
        parts.append(f"{len(updates)} public update(s); latest from {updates[-1].author.full_name}: \"{latest}\"")
    else:
        parts.append("No public updates yet.")
    return " ".join(parts)


# ---------------------------------------------------------------- triage
@dataclass
class Triage:
    category: Category
    category_confidence: float
    category_confident: bool
    category_explanation: str
    priority: str
    priority_confidence: float
    priority_confident: bool
    priority_explanation: str


def suggest_triage(ticket: Ticket) -> Triage:
    c = classify(f"{ticket.title}\n{ticket.description}")  # the requester's words only
    if c.category_matches:
        cat_ok = c.category_confidence >= CATEGORY_MIN_CONFIDENCE and c.category != Category.other
        shown = ", ".join(f'"{m}"' for m in c.category_matches[:5])
        cat_expl = f"Matched {shown}, which point to {c.category.value}."
        if not cat_ok:
            cat_expl += f" Other categories also matched (confidence {c.category_confidence:.0%}), so a person should decide."
    else:
        cat_ok = False
        cat_expl = "No recognised keywords, so there is no confident category suggestion. A person should triage this."
    if c.priority_matches:
        pri_conf = min(0.9, 0.6 + 0.1 * len(c.priority_matches))
        pri_ok = True
        shown = ", ".join(f'"{m}"' for m in c.priority_matches[:5])
        pri_expl = f"Matched {shown}, which indicate {c.priority.value} priority."
    else:
        pri_conf, pri_ok = 0.3, False
        pri_expl = "No urgency or low-priority wording found, so Medium is only the default, not a judgement."
    return Triage(
        category=c.category, category_confidence=c.category_confidence if c.category_matches else 0.0,
        category_confident=cat_ok, category_explanation=cat_expl,
        priority=c.priority.value, priority_confidence=pri_conf, priority_confident=pri_ok,
        priority_explanation=pri_expl,
    )


# ---------------------------------------------------------------- knowledge base lookups
def kb_query(ticket: Ticket, hint: str | None = None) -> str:
    text = normalize_whitespace(f"{ticket.title}. {ticket.description} {hint or ''}")
    return text[:QUERY_MAX_CHARS]


def kb_lookup(db: Session, stack: AiStack, agent: User, ticket: Ticket, hint: str | None = None) -> RagResult:
    """What the knowledge base says about this ticket, for the AGENT's eyes (staff documents allowed)."""
    return answer_question(db, stack, agent, kb_query(ticket, hint), audiences=("all", "staff"))


# ---------------------------------------------------------------- reply draft
@dataclass
class ReplyDraft:
    text: str
    citations: list[Citation] = field(default_factory=list)
    grounded: bool = False  # True when the draft contains knowledge-base steps
    confidence: float = 0.0
    note: str = ""


def _first_name(user: User) -> str:
    return (user.full_name.split() or ["there"])[0]


def build_reply_draft(
    db: Session, stack: AiStack, agent: User, ticket: Ticket, hint: str | None = None, tone: str = "standard"
) -> ReplyDraft:
    # PUBLIC documents only: the requester will read this text.
    result = answer_question(db, stack, agent, kb_query(ticket, hint), audiences=("all",))
    greeting = f"Hi {_first_name(ticket.requester)},\n\nThanks for contacting the service desk about \"{ticket.title.strip()}\"."
    closing = f"Kind regards,\n{agent.full_name}\nIT Service Desk"

    if result.type == "answer":
        steps = result.points[:1] if tone == "concise" else result.points
        body = "\n\n".join(p.text for p in steps)
        sources = "\n".join(
            f"- {c.document_name}" + (f", page {c.page_number}" if c.page_number is not None else "")
            for c in result.citations
        )
        follow = "Please let me know whether that fixes it." if tone == "concise" else (
            "Please try these steps and let me know whether that fixes it. If it does not, reply with any error "
            "message you see and I will look into it further."
        )
        text = f"{greeting}\n\nOur knowledge base suggests the following:\n\n{body}\n\nSource(s):\n{sources}\n\n{follow}\n\n{closing}"
        return ReplyDraft(text=text, citations=result.citations, grounded=True, confidence=round(result.top_score or 0.0, 2))

    category = suggest_triage(ticket).category
    question = CLARIFYING_QUESTIONS[category]
    text = (
        f"{greeting}\n\nI could not find a documented fix for this in our knowledge base, so I do not want to guess. "
        f"To help me investigate, could you tell me more? {question}\n\n{closing}"
    )
    return ReplyDraft(
        text=text, grounded=False, confidence=0.0,
        note="No relevant public knowledge-base article was found, so this draft asks for more detail instead of proposing a fix.",
    )


# ---------------------------------------------------------------- similar resolved tickets
@dataclass
class SimilarTicket:
    ticket_number: str | None
    title: str
    category: str
    resolution: str
    score: float
    resolved_at: datetime | None


def _embedding_text(ticket: Ticket) -> str:
    return f"{ticket.title}. {ticket.description}"[:QUERY_MAX_CHARS]


def _ensure_embeddings(db: Session, stack: AiStack, tickets: list[Ticket]) -> dict[int, np.ndarray]:
    """Vectors for the given tickets under the ACTIVE model; (re)built on demand and cached."""
    model = stack.embedder.name
    ids = [t.id for t in tickets]
    cached = {
        row.ticket_id: row
        for row in db.scalars(select(TicketEmbedding).where(TicketEmbedding.ticket_id.in_(ids)))
    } if ids else {}
    vectors: dict[int, np.ndarray] = {}
    missing: list[Ticket] = []
    for t in tickets:
        row = cached.get(t.id)
        if row and row.embedding_model == model:
            vectors[t.id] = from_bytes(row.embedding)
        else:
            missing.append(t)
    if missing:
        matrix = stack.embedder.embed_documents([_embedding_text(t) for t in missing])
        for t, vec in zip(missing, matrix):
            vectors[t.id] = vec
            row = cached.get(t.id)
            if row:
                row.embedding_model, row.embedding = model, to_bytes(vec)
            else:
                db.add(TicketEmbedding(ticket_id=t.id, embedding_model=model, embedding=to_bytes(vec)))
        db.commit()
    return vectors


def distinctive_tokens(text: str) -> set[str]:
    """Meaningful words of a ticket: stemmed, without stop words and without generic helpdesk words."""
    return set(content_tokens(text)) - GENERIC_STEMS


def is_similar(score: float, shared_distinctive: int, min_score: float) -> bool:
    """Two gates, like the knowledge-base pipeline. Similar overall (score) AND the same subject (words).

    * Two or more shared distinctive words ("vpn", "disconnect"): similar enough at the normal cut-off.
    * Exactly one: only when the score is clearly higher (a lone word like "password" is too ambiguous).
    * None: never, whatever the score."""
    if score < min_score or shared_distinctive == 0:
        return False
    if shared_distinctive >= MIN_SHARED_DISTINCTIVE:
        return True
    return score >= min_score + SINGLE_TERM_SCORE_MARGIN


def similar_resolved(db: Session, stack: AiStack, ticket: Ticket, limit: int = 3) -> list[SimilarTicket]:
    """Resolved/closed tickets that look like this one, with PERSONAL DATA REMOVED.

    Returned objects contain no requester, assignee, email, phone, internal note or private comment:
    only a ticket number, a redacted title, the category, a redacted resolution and a score."""
    candidates = list(db.scalars(
        select(Ticket)
        .where(Ticket.id != ticket.id, Ticket.status.in_([Status.resolved.value, Status.closed.value]))
        .order_by(Ticket.resolved_at.desc().nullslast(), Ticket.id.desc())
        .limit(MAX_SIMILAR_CANDIDATES)
    ))
    candidates = [t for t in candidates if resolution_text(t)]
    if not candidates:
        return []
    vectors = _ensure_embeddings(db, stack, candidates)
    query = stack.embedder.embed_query(_embedding_text(ticket))
    wanted = distinctive_tokens(_embedding_text(ticket))
    names = known_names(db)

    scored = []
    for t in candidates:
        score = float(np.dot(query, vectors[t.id]))
        shared = wanted & distinctive_tokens(_embedding_text(t))
        if is_similar(score, len(shared), stack.min_score):
            scored.append((score, t))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        SimilarTicket(
            ticket_number=t.ticket_number,
            title=redact(t.title, names),
            category=t.category,
            resolution=redact(resolution_text(t), names),
            score=round(score, 3),
            resolved_at=t.resolved_at,
        )
        for score, t in scored[:limit]
    ]

