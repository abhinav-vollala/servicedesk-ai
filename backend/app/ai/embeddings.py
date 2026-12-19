"""Embedding providers.

An embedder turns text into a unit-length vector, so cosine similarity is a plain dot product.
Everything else in the app talks to the `EmbeddingProvider` interface only, so another provider
(for example a hosted one) would be one more subclass; nothing else would change.

Two local implementations:
  * SemanticEmbedder - a small neural model (BGE-small via ONNX). Understands meaning, so
    "my VPN drops" matches a document that says "the VPN disconnects".
  * LexicalEmbedder  - hashed word/phrase counts. No dependencies and fully deterministic, but it
    only matches shared words. Used for tests and as an offline fallback. NOT semantic.
"""
import logging
import threading
import zlib
from abc import ABC, abstractmethod

import numpy as np

from app.ai.textutil import STOPWORDS, stem, tokenize

logger = logging.getLogger("servicedesk.embeddings")


class EmbeddingError(RuntimeError):
    """The embedding provider is unavailable or failed."""


class EmbeddingProvider(ABC):
    name: str  # stored with every indexed document, so we never mix vectors from different models
    kind: str  # "semantic" | "lexical"
    family: str  # "local" | "ibm"
    dimension: int
    # Similarity cut-offs. Scales differ per model, so each embedder carries calibrated defaults
    # (see eval/README.md for how they were chosen). Settings can override them.
    default_min_score: float  # a passage must reach this to be used at all

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> np.ndarray:
        """(n, dimension) float32, rows L2-normalised."""

    @abstractmethod
    def embed_query(self, text: str) -> np.ndarray:
        """(dimension,) float32, L2-normalised."""

    def describe(self) -> dict:
        return {"name": self.name, "kind": self.kind, "family": self.family, "dimension": self.dimension}


def _normalise(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (matrix / norms).astype(np.float32)


class LexicalEmbedder(EmbeddingProvider):
    """Signed feature hashing over stemmed words, word pairs and word fragments."""

    kind = "lexical"
    family = "local"
    dimension = 2048
    name = "local-lexical:hashing-v1"  # bump the suffix if the algorithm below changes
    default_min_score = 0.10

    def _vector(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimension, dtype=np.float32)
        words = [stem(t) for t in tokenize(text) if t not in STOPWORDS]
        counts: dict[str, int] = {}  # how many times each feature occurs

        def add(feature: str) -> None:
            counts[feature] = counts.get(feature, 0) + 1

        for word in words:
            add(word)
            if len(word) >= 6:  # fragments let "reinstall" partly match "install"
                for i in range(len(word) - 2):
                    add("#" + word[i : i + 3])
        for a, b in zip(words, words[1:]):
            add(f"{a}_{b}")  # word pairs reward matching phrases, not just matching words

        for feature, count in counts.items():
            weight = 0.3 if feature.startswith("#") else 1.0  # fragments count for less
            h = zlib.crc32(feature.encode("utf-8"))  # crc32 is stable across runs (hash() is not)
            sign = 1.0 if (h >> 31) & 1 else -1.0  # random signs make hash collisions cancel out
            vec[h % self.dimension] += sign * weight * (1.0 + np.log(count))  # damped term frequency
        return vec

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        return _normalise(np.stack([self._vector(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([text])[0]


class SemanticEmbedder(EmbeddingProvider):
    """BGE-small-en-v1.5 (quantised ONNX) through the `fastembed` library. Runs on CPU."""

    kind = "semantic"
    family = "local"
    dimension = 384
    default_min_score = 0.60

    def __init__(self, model_name: str, cache_dir: str):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:
            raise EmbeddingError("The 'fastembed' package is not installed.") from exc
        self.name = f"local-semantic:{model_name}"
        self._lock = threading.Lock()  # onnxruntime sessions are fine to share, but keep calls tidy
        try:
            # Prefer files already on disk (no network); download only if they are missing.
            try:
                self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir, local_files_only=True)
            except Exception:
                logger.info("Embedding model not cached yet; downloading %s ...", model_name)
                self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)
        except Exception as exc:  # download blocked, disk full, corrupt cache...
            raise EmbeddingError(f"Could not load embedding model '{model_name}': {exc}") from exc

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        with self._lock:
            return _normalise(np.array(list(self._model.embed(texts)), dtype=np.float32))

    def embed_query(self, text: str) -> np.ndarray:
        with self._lock:
            # query_embed adds the instruction prefix BGE models expect for search queries.
            return _normalise(np.array(list(self._model.query_embed([text])), dtype=np.float32))[0]
