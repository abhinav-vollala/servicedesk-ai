import logging
from typing import BinaryIO

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.ai import ingestion
from app.ai.ingestion import IngestionError
from app.ai.rag import audiences_for, retrieve
from app.ai.stack import AiStack
from app.config import get_settings
from app.database import get_db
from app.deps import get_stack, require_roles
from app.enums import Role
from app.models import KbChunk, KbDocument, User
from app.schemas import (
    Audience, ChunkOut, DocumentOut, DocumentUpdate, ReindexSummary, SearchHit, SearchRequest,
)

logger = logging.getLogger("servicedesk.kb")
router = APIRouter(prefix="/api/kb", tags=["knowledge-base"])

staff_only = require_roles(Role.agent, Role.admin)  # read access
admin_only = require_roles(Role.admin)  # upload / delete / re-index / change audience
READ_CHUNK = 1024 * 1024


def _fail(exc: IngestionError) -> HTTPException:
    return HTTPException(exc.status_code, exc.message)


def _out(doc: KbDocument, stack: AiStack) -> DocumentOut:
    out = DocumentOut.model_validate(doc)
    out.stale = doc.embedding_model != stack.embedder.name
    return out


def _read_limited(stream: BinaryIO, max_bytes: int) -> bytes:
    """Read an upload in 1 MB pieces and stop as soon as it exceeds the limit."""
    data = bytearray()
    while piece := stream.read(READ_CHUNK):
        data.extend(piece)
        if len(data) > max_bytes:
            raise IngestionError(413, f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    return bytes(data)


def _get_doc(db: Session, doc_id: int) -> KbDocument:
    doc = db.scalars(
        select(KbDocument).options(joinedload(KbDocument.uploader)).where(KbDocument.id == doc_id)
    ).first()
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


@router.get("/status")
def kb_status(db: Session = Depends(get_db), stack: AiStack = Depends(get_stack), _user: User = Depends(staff_only)):
    docs = db.scalar(select(func.count()).select_from(KbDocument)) or 0
    chunks = db.scalar(select(func.count()).select_from(KbChunk)) or 0
    stale = db.scalar(
        select(func.count()).select_from(KbDocument).where(KbDocument.embedding_model != stack.embedder.name)
    ) or 0
    settings = get_settings()
    return {
        "ai": stack.describe(),
        "documents": docs,
        "chunks": chunks,
        "stale_documents": stale,
        "max_upload_mb": settings.max_upload_mb,
        "allowed_types": ["pdf", "txt"],
    }


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db), stack: AiStack = Depends(get_stack), _user: User = Depends(staff_only)):
    docs = db.scalars(
        select(KbDocument).options(joinedload(KbDocument.uploader)).order_by(KbDocument.created_at.desc(), KbDocument.id.desc())
    ).all()
    return [_out(d, stack) for d in docs]


@router.post("/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    request: Request,
    file: UploadFile = File(...),
    audience: Audience = Form("all"),
    db: Session = Depends(get_db),
    stack: AiStack = Depends(get_stack),
    admin: User = Depends(admin_only),
):
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")
    # Cheap early rejection for honest clients. The streaming check below is the real limit.
    if declared and declared.isdigit() and int(declared) > max_bytes + READ_CHUNK:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    try:
        data = _read_limited(file.file, max_bytes)
        doc = ingestion.ingest_document(db, stack, admin, file.filename, data, audience)
    except IngestionError as exc:
        logger.info("Upload rejected (%s): %s", exc.status_code, exc.message)
        raise _fail(exc) from exc
    return _out(_get_doc(db, doc.id), stack)


@router.get("/documents/{doc_id}/chunks", response_model=list[ChunkOut])
def list_chunks(
    doc_id: int, limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), _user: User = Depends(staff_only),
):
    _get_doc(db, doc_id)
    return db.scalars(
        select(KbChunk).where(KbChunk.document_id == doc_id).order_by(KbChunk.chunk_index).limit(limit).offset(offset)
    ).all()


@router.patch("/documents/{doc_id}", response_model=DocumentOut)
def update_document(
    doc_id: int, payload: DocumentUpdate, db: Session = Depends(get_db),
    stack: AiStack = Depends(get_stack), _admin: User = Depends(admin_only),
):
    doc = _get_doc(db, doc_id)
    doc.audience = payload.audience
    db.commit()
    return _out(doc, stack)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(doc_id: int, db: Session = Depends(get_db), _admin: User = Depends(admin_only)):
    ingestion.delete_document(db, _get_doc(db, doc_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/documents/{doc_id}/reindex", response_model=DocumentOut)
def reindex_document(
    doc_id: int, db: Session = Depends(get_db), stack: AiStack = Depends(get_stack), _admin: User = Depends(admin_only),
):
    doc = _get_doc(db, doc_id)
    try:
        ingestion.reindex_document(db, stack, doc)
    except IngestionError as exc:
        raise _fail(exc) from exc
    return _out(doc, stack)


@router.post("/reindex-all", response_model=ReindexSummary)
def reindex_all(db: Session = Depends(get_db), stack: AiStack = Depends(get_stack), _admin: User = Depends(admin_only)):
    """Needed after switching embedder: old vectors are not comparable with new ones."""
    done, failed = 0, []
    for doc in db.scalars(select(KbDocument).order_by(KbDocument.id)).all():
        try:
            ingestion.reindex_document(db, stack, doc)
            done += 1
        except IngestionError as exc:
            failed.append(f"{doc.filename}: {exc.message}")
    return ReindexSummary(reindexed=done, failed=failed)


@router.post("/search", response_model=list[SearchHit])
def search(
    payload: SearchRequest, db: Session = Depends(get_db), stack: AiStack = Depends(get_stack),
    user: User = Depends(staff_only),
):
    """Retrieval debugger: shows ranked passages and scores with no answer generation."""
    passages = retrieve(db, stack, payload.query, audiences_for(user.role), payload.top_k)
    return [
        SearchHit(
            chunk_id=p.chunk_id, document_id=p.document_id, document_name=p.document_name,
            page_number=p.page_number, heading=p.heading, score=round(p.score, 4),
            above_threshold=p.score >= stack.min_score, audience=p.audience, text=p.text,
        )
        for p in passages
    ]
