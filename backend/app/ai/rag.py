"""The RAG pipeline: classify -> (clarify?) -> retrieve -> gates -> generate -> verify.

Every refusal path returns the same fixed text, so the assistant can never "improvise" an answer
when the knowledge base has nothing relevant. Two independent gates decide whether a passage may
be used to answer:
  1. Semantic gate - the passage's similarity to the question must reach `min_score`. This finds
     the right topic, even when the question is worded differently from the document.
  2. Coverage gate - the passage must contain at least `min_term_coverage` of the question's content
     words. Topic-level similarity cannot tell "How do I reinstall the VPN client?" (answered in the
     VPN guide) from "How do I configure the VPN on my Linux server?" (same topic, not covered). The
     second question brings new key terms the passage lacks, which the coverage gate notices.
"""
import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.ai.classifier import Classification, classify
from app.ai.generation import NO_ANSWER_TEXT, AnswerPoint, Citation, verify_answer
from app.ai.stack import AiStack
from app.ai.textutil import content_tokens, tokenize
from app.ai.vectorstore import Passage
from app.config import get_settings
from app.enums import Category, Role
from app.models import User

logger = logging.getLogger("servicedesk.rag")

CLARIFYING_QUESTIONS = {
    Category.network: "Which connection is affected (VPN, Wi-Fi or wired), and what exactly happens when it fails?",
    Category.hardware: "Which device is affected, and what do you see or hear when the problem happens?",
    Category.software: "Which application is affected, and what error message or behaviour do you see?",
    Category.account_access: "Which account or system can you not access, and what message do you get?",
    Category.email: "Is this about sending, receiving or signing in to your email, and do you see an error?",
    Category.other: "Could you give me a bit more detail? Which system or device is involved, and what happens?",
}


@dataclass
class RagResult:
    type: str  # "answer" | "no_answer" | "clarification"
    text: str
    citations: list[Citation] = field(default_factory=list)
    points: list[AnswerPoint] = field(default_factory=list)
    classification: Classification | None = None
    retrieved: list[Passage] = field(default_factory=list)  # what the search returned (debugging / eval)
    top_score: float | None = None
    follow_up: str | None = None
    # Why a question was not answered: no_passages | below_score | low_coverage | unverified.
    reason: str | None = None
    issues: list[str] = field(default_factory=list)
    query: str = ""  # the text actually searched (the question plus any earlier context)


def audiences_for(role: str) -> tuple[str, ...]:
    """Which document audiences a role may retrieve from. Employees never see staff-only material."""
    return ("all",) if role == Role.employee else ("all", "staff")


def retrieve(db: Session, stack: AiStack, query: str, audiences: tuple[str, ...], top_k: int | None = None) -> list[Passage]:
    settings = get_settings()
    return stack.vector_store.search(
        db,
        stack.embedder.embed_query(query),
        embedding_model=stack.embedder.name,
        audiences=audiences,
        top_k=top_k or settings.rag_top_k,
    )


def term_coverage(question: str, passage_texts: list[str]) -> float:
    """Fraction of the question's content words (stemmed, stop words removed) found in the passages."""
    wanted = set(content_tokens(question))
    if not wanted:
        return 1.0
    available = set(content_tokens(" ".join(passage_texts)))
    return len(wanted & available) / len(wanted)


FOLLOW_UP_STARTS = (
    "and ", "what about", "how about", "also ", "what if", "then ", "but ", "same for", "does that", "is that",
    "why ", "ok and", "okay and",
)
PRONOUNS = {"it", "that", "this", "they", "them", "those", "these", "there"}


def is_follow_up(question: str) -> bool:
    """Does this message depend on the previous one? ("and on a Mac?", "what about Outlook?", "does that work on it?")

    A deliberately simple rule: it starts with a continuation phrase, or it is very short and leans on a
    pronoun. A message that stands on its own is searched on its own, so topics do not bleed together."""
    text = question.strip().lower()
    if text.startswith(FOLLOW_UP_STARTS):
        return True
    return len(content_tokens(text)) <= 3 and bool(set(tokenize(text)) & PRONOUNS)


def needs_clarification(question: str, classification: Classification) -> bool:
    """A message with almost no content and no recognisable topic ("it's broken", "help")."""
    return len(content_tokens(question)) <= 2 and classification.category == Category.other


def _refuse(reason: str, classification: Classification, passages: list[Passage], top: float | None, issues=None) -> RagResult:
    return RagResult(
        type="no_answer", text=NO_ANSWER_TEXT, classification=classification, retrieved=passages,
        top_score=top, reason=reason, issues=issues or [],
    )


def answer_question(
    db: Session, stack: AiStack, user: User, question: str, context_question: str | None = None,
    audiences: tuple[str, ...] | None = None,
) -> RagResult:
    """`context_question` is earlier conversation context (a clarification answer or a follow-up).
    `audiences` overrides which documents may be used. Agent Assist passes ("all",) when drafting a
    reply the requester will read, so staff-only material can never be copied into it."""
    full_query = f"{context_question} {question}" if context_question else question
    result = _answer(db, stack, user, full_query, audiences or audiences_for(user.role))
    result.query = full_query
    return result


def _answer(db: Session, stack: AiStack, user: User, full_query: str, audiences: tuple[str, ...]) -> RagResult:
    classification = classify(full_query)

    if needs_clarification(full_query, classification):
        follow_up = CLARIFYING_QUESTIONS[classification.category]
        return RagResult(type="clarification", text=follow_up, classification=classification, follow_up=follow_up)

    passages = retrieve(db, stack, full_query, audiences)
    top = passages[0].score if passages else None
    if not passages:
        return _refuse("no_passages", classification, passages, top)
    relevant = [p for p in passages if p.score >= stack.min_score]
    if not relevant:
        return _refuse("below_score", classification, passages, top)

    generated = stack.generator.generate(full_query, relevant)
    if generated is None:
        return _refuse("below_score", classification, passages, top)

    cited_texts = [p.text for p in relevant if p.chunk_id in {c.chunk_id for c in generated.citations}]
    if term_coverage(full_query, cited_texts) < stack.min_term_coverage:
        return _refuse("low_coverage", classification, passages, top)

    issues = verify_answer(generated, relevant)
    if issues:
        # Never show an answer we could not verify. Log it so a developer can investigate.
        logger.error("Answer failed verification and was withheld: %s", issues)
        return _refuse("unverified", classification, passages, top, issues)
    return RagResult(
        type="answer", text=generated.text, citations=generated.citations, points=generated.points,
        classification=classification, retrieved=passages, top_score=top,
    )
