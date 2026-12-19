"""Heuristic checks that an answer is supported by the text it cites.

`sentence_support` is the fraction of a sentence's content words (stemmed, stop words removed,
numbers included) that also appear in the source text. A fabricated sentence usually introduces
words or numbers that are nowhere in the sources, so its support is low. This is a heuristic: it
cannot catch a sentence that rearranges true words into a false claim. The evaluation reports it as
such. Quotes copied word-for-word score 1.0.
"""
import re

from app.ai.textutil import content_tokens, normalize_whitespace

CITATION_MARKER = re.compile(r"\[(\d+)\]")
SUPPORT_THRESHOLD = 0.8


def strip_markers(text: str) -> str:
    return normalize_whitespace(CITATION_MARKER.sub("", text))


def cited_numbers(text: str) -> list[int]:
    return [int(n) for n in CITATION_MARKER.findall(text)]


def sentence_support(sentence: str, context: str) -> float:
    words = set(content_tokens(strip_markers(sentence)))
    if not words:
        return 1.0  # nothing to verify (e.g. only stop words)
    available = set(content_tokens(context))
    return len(words & available) / len(words)


def faithfulness(statements: list[str], context: str, threshold: float = SUPPORT_THRESHOLD) -> tuple[float, list[str]]:
    """Return (fraction of statements supported by `context`, the unsupported statements)."""
    if not statements:
        return 1.0, []
    unsupported = [s for s in statements if sentence_support(s, context) < threshold]
    return 1 - len(unsupported) / len(statements), unsupported
