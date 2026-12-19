"""Chooses which providers are active and reports it honestly.

Only local providers exist. The project follows a local-only roadmap: no IBM service is called or tested.
`AI_MODE=ibm` is refused with a 503; it never silently falls back and pretends to be IBM. A watsonx provider
could be added behind this same factory later.
"""
import logging
from dataclasses import dataclass
from functools import lru_cache

from app.ai.embeddings import EmbeddingError, EmbeddingProvider, LexicalEmbedder, SemanticEmbedder
from app.ai.generation import AnswerGenerator, ExtractiveGenerator
from app.ai.vectorstore import SqliteVectorStore, VectorStore
from app.config import get_settings

logger = logging.getLogger("servicedesk.ai")

# A passage must share at least this fraction of the question's content words to answer it.
DEFAULT_MIN_TERM_COVERAGE = 0.30


class AiUnavailable(RuntimeError):
    """The configured AI mode cannot be used. The message is safe to show to a user."""


@dataclass
class AiStack:
    mode: str  # "local" | "ibm"
    embedder: EmbeddingProvider
    generator: AnswerGenerator
    vector_store: VectorStore
    min_score: float
    min_term_coverage: float
    notes: list[str]

    def describe(self) -> dict:
        return {
            "mode": self.mode,
            "mode_label": "Local fallback (no IBM)" if self.mode == "local" else "IBM watsonx",
            "embedder": self.embedder.describe(),
            "generator": {"name": self.generator.name, "kind": self.generator.kind},
            "thresholds": {"min_score": self.min_score, "min_term_coverage": self.min_term_coverage},
            "notes": self.notes,
        }


def build_local_stack(embedder_choice: str | None = None) -> AiStack:
    settings = get_settings()
    choice = embedder_choice or settings.embedder
    notes: list[str] = []
    if choice == "lexical":
        embedder: EmbeddingProvider = LexicalEmbedder()
    elif choice in ("semantic", "auto"):
        try:
            embedder = SemanticEmbedder(settings.semantic_model, settings.model_cache_dir)
        except EmbeddingError as exc:
            if choice == "semantic":
                raise AiUnavailable(f"Semantic embedding model unavailable: {exc}") from exc
            logger.warning("Falling back to the lexical embedder: %s", exc)
            notes.append("Semantic model unavailable, using the weaker lexical fallback (word matching only).")
            embedder = LexicalEmbedder()
    else:
        raise AiUnavailable(f"Unknown EMBEDDER value '{choice}'. Use auto, semantic or lexical.")

    if embedder.kind == "lexical" and not notes:
        notes.append("Lexical embedder: matches shared words only, not meaning.")
    return AiStack(
        mode="local",
        embedder=embedder,
        generator=ExtractiveGenerator(),
        vector_store=SqliteVectorStore(),
        min_score=settings.rag_min_score if settings.rag_min_score is not None else embedder.default_min_score,
        min_term_coverage=(
            settings.rag_min_term_coverage if settings.rag_min_term_coverage is not None else DEFAULT_MIN_TERM_COVERAGE
        ),
        notes=notes,
    )


@lru_cache
def get_ai_stack() -> AiStack:
    """FastAPI dependency. Cached so the embedding model is loaded once per process."""
    mode = get_settings().ai_mode
    if mode == "local":
        return build_local_stack()
    if mode == "ibm":
        raise AiUnavailable(
            "AI_MODE=ibm is selected, but the IBM watsonx providers are not implemented (this project runs "
            "locally only). Set AI_MODE=local."
        )
    raise AiUnavailable(f"Unknown AI_MODE '{mode}'. Use local or ibm.")
