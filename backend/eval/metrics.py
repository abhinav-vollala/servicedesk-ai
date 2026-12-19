"""Pure metric functions for the evaluation. No database, no models: easy to unit-test."""
from dataclasses import dataclass

from app.ai.chunking import split_sentences
from app.ai.faithfulness import faithfulness, strip_markers


def is_relevant(doc_name: str, page: int | None, expected_doc: str, expected_page: int | None) -> bool:
    """A passage is relevant if it comes from the expected document (and expected page, if given)."""
    return doc_name == expected_doc and (expected_page is None or page == expected_page)


def first_relevant_rank(passages, expected_doc: str, expected_page: int | None) -> int | None:
    """1-based rank of the first relevant passage, or None if none was retrieved."""
    for rank, p in enumerate(passages, start=1):
        if is_relevant(p.document_name, p.page_number, expected_doc, expected_page):
            return rank
    return None


@dataclass
class RetrievalSummary:
    n: int
    hit_at_1: float
    hit_at_3: float
    hit_at_5: float
    mrr: float


def summarise_retrieval(ranks: list[int | None]) -> RetrievalSummary:
    n = len(ranks)
    if n == 0:
        return RetrievalSummary(0, 0.0, 0.0, 0.0, 0.0)
    hit = lambda k: sum(1 for r in ranks if r is not None and r <= k) / n  # noqa: E731
    mrr = sum(1 / r for r in ranks if r) / n
    return RetrievalSummary(n, hit(1), hit(3), hit(5), mrr)


def facts_satisfied(answer: str, groups: list[list[str]]) -> bool:
    """Every group must be satisfied; a group is satisfied if ANY of its strings is in the answer."""
    lowered = answer.lower()
    return all(any(option.lower() in lowered for option in group) for group in groups)


def citation_precision_recall(citations, expected_doc: str, expected_page: int | None) -> tuple[float, float]:
    """precision: share of citations pointing at the expected source. recall: 1 if any does."""
    if not citations:
        return 0.0, 0.0
    good = sum(1 for c in citations if is_relevant(c.document_name, c.page_number, expected_doc, expected_page))
    return good / len(citations), 1.0 if good else 0.0


def answer_statements(points) -> list[str]:
    """The factual statements of an answer: each point's text, split into sentences."""
    statements: list[str] = []
    for point in points:
        for line in point.text.split("\n"):
            statements.extend(split_sentences(strip_markers(line)))
    return [s for s in statements if s]


def answer_faithfulness(points, context: str) -> tuple[float, list[str]]:
    return faithfulness(answer_statements(points), context)


def accuracy(pairs: list[tuple[str, str]]) -> float:
    return sum(1 for expected, predicted in pairs if expected == predicted) / len(pairs) if pairs else 0.0
