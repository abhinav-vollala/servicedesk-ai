"""Knowledge-base ingestion: validate -> extract -> chunk -> embed -> store (and re-index / delete).

Order matters for safety: everything that can fail (validation, parsing, embedding) happens
BEFORE anything is written, so a rejected upload leaves no trace in the database or on disk.
"""
import hashlib
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.chunking import chunk_pages
from app.ai.embeddings import EmbeddingError
from app.ai.extraction import ExtractedDocument, ExtractionError, extract_pdf, extract_txt
from app.ai.stack import AiStack
from app.ai.vectorstore import to_bytes
from app.config import get_settings
from app.models import KbChunk, KbDocument, User

logger = logging.getLogger("servicedesk.ingestion")

ALLOWED_TYPES = {".pdf": "pdf", ".txt": "txt"}
EMBED_BATCH = 32


class IngestionError(Exception):
    """A user-facing problem with an upload. `status_code` is the HTTP status to return."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def clean_display_name(raw: str | None) -> str:
    """The name shown in the UI and in citations. Never used to build a file path."""
    name = Path((raw or "").replace("\\", "/")).name  # drop any directory part
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:200]


def validate_upload(filename: str | None, data: bytes) -> tuple[str, str]:
    """Check name, size and content signature. Returns (display_name, file_type)."""
    settings = get_settings()
    display = clean_display_name(filename)
    if not display:
        raise IngestionError(400, "The file has no name.")
    suffix = Path(display).suffix.lower()
    if suffix not in ALLOWED_TYPES:
        raise IngestionError(415, "Only PDF and TXT files are supported.")
    if len(data) == 0:
        raise IngestionError(400, "The file is empty.")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise IngestionError(413, f"The file is larger than the {settings.max_upload_mb} MB limit.")
    file_type = ALLOWED_TYPES[suffix]
    # The extension is only a claim. Check the content really looks like that type.
    if file_type == "pdf" and b"%PDF-" not in data[:1024]:
        raise IngestionError(415, "This file is not a valid PDF (wrong file signature).")
    return display, file_type


def _extract(data: bytes, file_type: str) -> ExtractedDocument:
    settings = get_settings()
    try:
        if file_type == "pdf":
            return extract_pdf(data, settings.max_pdf_pages, settings.max_extracted_chars)
        return extract_txt(data, settings.max_extracted_chars)
    except ExtractionError as exc:
        raise IngestionError(422, str(exc)) from exc


def _build_chunks(document: ExtractedDocument, doc_title: str, stack: AiStack):
    settings = get_settings()
    chunks = chunk_pages(document.pages, settings.chunk_chars, settings.chunk_overlap_chars)
    if not chunks:
        raise IngestionError(422, "No usable text was found in this file.")
    # The embedded text includes the document title and heading, which anchor the topic. The text
    # that is stored and later quoted in answers is the chunk itself, unchanged.
    texts = [" - ".join(part for part in (doc_title, c.heading, c.text) if part) for c in chunks]
    vectors = []
    try:
        for i in range(0, len(texts), EMBED_BATCH):
            vectors.extend(stack.embedder.embed_documents(texts[i : i + EMBED_BATCH]))
    except EmbeddingError as exc:
        raise IngestionError(503, f"The embedding provider is unavailable: {exc}") from exc
    return chunks, vectors


def _title(display_name: str) -> str:
    return Path(display_name).stem.replace("_", " ").replace("-", " ")


def _uploads_dir() -> Path:
    path = Path(get_settings().uploads_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _fill_chunks(db: Session, doc: KbDocument, chunks, vectors) -> None:
    for chunk, vector in zip(chunks, vectors):
        db.add(
            KbChunk(
                document=doc, chunk_index=chunk.index, text=chunk.text, page_number=chunk.page_number,
                heading=chunk.heading, embedding=to_bytes(vector),
            )
        )
    doc.chunk_count = len(chunks)


def ingest_document(db: Session, stack: AiStack, user: User, filename: str | None, data: bytes, audience: str) -> KbDocument:
    display, file_type = validate_upload(filename, data)
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.scalar(select(KbDocument).where(KbDocument.content_hash == digest))
    if duplicate:
        raise IngestionError(409, f"This file was already uploaded as '{duplicate.filename}'.")

    extracted = _extract(data, file_type)
    chunks, vectors = _build_chunks(extracted, _title(display), stack)

    stored_name = f"{uuid.uuid4().hex}.{file_type}"
    path = _uploads_dir() / stored_name
    path.write_bytes(data)
    try:
        doc = KbDocument(
            filename=display, file_type=file_type, uploaded_by=user.id, status="ready", size_bytes=len(data),
            page_count=extracted.page_count, content_hash=digest, audience=audience, stored_name=stored_name,
            embedding_model=stack.embedder.name, indexed_at=datetime.now(timezone.utc),
        )
        db.add(doc)
        _fill_chunks(db, doc, chunks, vectors)
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)  # do not leave an orphan file behind
        raise
    logger.info("Indexed document id=%s (%s chunks) with %s", doc.id, doc.chunk_count, stack.embedder.name)
    return doc


def reindex_document(db: Session, stack: AiStack, doc: KbDocument) -> KbDocument:
    """Re-read the stored file and rebuild its chunks and embeddings (after a model change, say)."""
    path = _uploads_dir() / (doc.stored_name or "missing")
    if not doc.stored_name or not path.is_file():
        raise IngestionError(409, "The original file is missing from storage. Delete this document and upload it again.")
    extracted = _extract(path.read_bytes(), doc.file_type)
    chunks, vectors = _build_chunks(extracted, _title(doc.filename), stack)  # may raise: old index stays untouched
    try:
        doc.chunks.clear()
        db.flush()
        _fill_chunks(db, doc, chunks, vectors)
        doc.page_count = extracted.page_count
        doc.embedding_model = stack.embedder.name
        doc.indexed_at = datetime.now(timezone.utc)
        doc.status, doc.error = "ready", None
        db.commit()
    except Exception:
        db.rollback()
        raise
    logger.info("Re-indexed document id=%s (%s chunks) with %s", doc.id, doc.chunk_count, stack.embedder.name)
    return doc


def delete_document(db: Session, doc: KbDocument) -> None:
    stored = doc.stored_name
    db.delete(doc)  # cascades to its chunks (and their embeddings)
    db.commit()
    if stored:
        (_uploads_dir() / stored).unlink(missing_ok=True)
    logger.info("Deleted document id=%s", doc.id)
