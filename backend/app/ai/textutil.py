"""Small text helpers shared by the lexical embedder, the classifier and the faithfulness checks."""
import re

STOPWORDS = frozenset(
    """a about above after again all also am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has have
    having he her here hers him his how i if in into is it its itself just me more most my myself no nor
    not now of off on once only or other our ours out over own same she should so some such than that the
    their theirs them then there these they this those through to too under until up very was we were what
    when where which while who whom why will with would you your yours yourself please thanks thank hi
    hello need want get got""".split()
)

_TOKEN = re.compile(r"[a-z0-9]+")


def stem(token: str) -> str:
    """Very light suffix stripping so 'disconnecting' and 'disconnects' match 'disconnect'."""
    if len(token) <= 4 or token.isdigit():
        return token
    for suffix in ("ing", "ed", "es", "ly", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            if suffix == "s" and token.endswith("ss"):
                continue
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    """Lower-cased word tokens (stop words kept, no stemming)."""
    return _TOKEN.findall(text.lower())


def content_tokens(text: str) -> list[str]:
    """Stemmed tokens with stop words removed: the 'meaningful' words of a text."""
    return [stem(t) for t in tokenize(text) if t not in STOPWORDS]


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
