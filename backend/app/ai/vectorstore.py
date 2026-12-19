"""Vector storage and similarity search.

Embeddings are stored next to their text in the `kb_chunks` table (float32 bytes). A search loads
the candidate vectors into one numpy matrix and takes a dot product, which is exact (not
approximate) and takes milliseconds for thousands of chunks. Keeping vectors and metadata in the
same database means delete / re-index are single transactions and can never go out of sync.

If the knowledge base ever outgrows this (tens of thousands of chunks), implement `VectorStore`
with a dedicated engine; callers only use `search()`.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import KbChunk, KbDocument


@dataclass
class Passage:
    """A retrieved chunk with everything a citation needs."""

    chunk_id: int
    document_id: int
    document_name: str
    page_number: int | None
    heading: str | None
    text: str
    score: float
    audience: str


def to_bytes(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def from_bytes(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


class VectorStore(ABC):
    @abstractmethod
    def search(
        self, db: Session, query_vector: np.ndarray, *, embedding_model: str,
        audiences: tuple[str, ...], top_k: int,
    ) -> list[Passage]:
        ...


class SqliteVectorStore(VectorStore):
    def search(self, db, query_vector, *, embedding_model, audiences, top_k):
        # The audience and model filters run in SQL, *before* any similarity is computed, so a
        # document the caller may not see can never be scored, ranked or returned.
        rows = db.execute(
            select(KbChunk.id, KbChunk.embedding)
            .join(KbDocument, KbChunk.document_id == KbDocument.id)
            .where(
                KbDocument.status == "ready",
                KbDocument.embedding_model == embedding_model,
                KbDocument.audience.in_(audiences),
                KbChunk.embedding.is_not(None),
            )
        ).all()
        dim = query_vector.shape[0]
        usable = [(cid, from_bytes(blob)) for cid, blob in rows if blob and len(blob) == dim * 4]
        if not usable:
            return []
        matrix = np.stack([vec for _, vec in usable])
        scores = matrix @ query_vector  # cosine similarity, because every vector has unit length
        best = np.argsort(-scores)[:top_k]
        ids = [usable[i][0] for i in best]
        score_by_id = {usable[i][0]: float(scores[i]) for i in best}

        chunks = {
            c.id: c
            for c in db.scalars(select(KbChunk).where(KbChunk.id.in_(ids))).all()
        }
        passages = []
        for cid in ids:  # keep best-first order
            chunk = chunks[cid]
            doc = chunk.document
            passages.append(
                Passage(
                    chunk_id=chunk.id, document_id=doc.id, document_name=doc.filename,
                    page_number=chunk.page_number, heading=chunk.heading, text=chunk.text,
                    score=score_by_id[cid], audience=doc.audience,
                )
            )
        return passages
