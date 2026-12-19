"""SQLAlchemy ORM models. One class = one table (see the Phase 1 design)."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.database import Base
from app.enums import Category, Priority, Role, Status, SuggestionStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Store UTC, and always hand back timezone-aware UTC datetimes.

    SQLite drops timezone info, which would make the API return times without
    a "Z" and the browser would misread them as local time.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    department: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default=Role.employee.value, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open / resolved / ticketed
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.id"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    sender: Mapped[str] = mapped_column(String(20))  # user / assistant
    content: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provider: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_number: Mapped[Optional[str]] = mapped_column(String(20), unique=True, index=True)
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    assignee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), index=True, nullable=True)
    conversation_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("conversations.id"), unique=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default=Category.other.value, index=True)
    priority: Mapped[str] = mapped_column(String(20), default=Priority.medium.value, index=True)
    status: Mapped[str] = mapped_column(String(20), default=Status.open.value, index=True)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_resolution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # staff-written fix summary
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    # Phase 7: who set each field (see FieldSource). Rows that existed before Phase 7 migrate as "human",
    # so automation never overrides them; new rows start as "default" until somebody or something chooses.
    category_source: Mapped[str] = mapped_column(String(12), default="default", server_default="human")
    priority_source: Mapped[str] = mapped_column(String(12), default="default", server_default="human")
    assignee_source: Mapped[str] = mapped_column(String(12), default="default", server_default="human")
    # Phase 7 SLA. NULL sla_due_at = not tracked (tickets from before Phase 7 stay untracked).
    sla_started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    sla_due_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True, index=True)
    sla_paused_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)  # set while "waiting"
    sla_paused_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sla_warned_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    sla_breached_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    # Two foreign keys point at users, so each relationship must say which one it uses.
    requester: Mapped[User] = relationship(foreign_keys=[requester_id])
    assignee: Mapped[Optional[User]] = relationship(foreign_keys=[assignee_id])
    comments: Mapped[list["TicketComment"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketComment.id"
    )
    suggestions: Mapped[list["AiSuggestion"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan"
    )
    events: Mapped[list["WorkflowEvent"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="WorkflowEvent.id"
    )


class TicketComment(Base):
    __tablename__ = "ticket_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    is_internal: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="comments")
    author: Mapped[User] = relationship()


class AiSuggestion(Base):
    """A draft reply written by the AI. Nothing reaches the employee until a human approves it."""

    __tablename__ = "ai_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    draft_text: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=SuggestionStatus.pending.value)
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Phase 6
    kind: Mapped[str] = mapped_column(String(20), default="reply", server_default="reply")
    edited_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # what was actually published, if changed
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    regenerated_from: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    published_comment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    generator: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)

    ticket: Mapped[Ticket] = relationship(back_populates="suggestions")
    reviewer: Mapped[Optional[User]] = relationship(foreign_keys=[reviewed_by])


class TicketEmbedding(Base):
    """Cached search vector for a resolved ticket (title + description), for 'similar tickets'.
    Rebuilt automatically when the active embedding model changes."""

    __tablename__ = "ticket_embeddings"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), unique=True, index=True)
    embedding_model: Mapped[str] = mapped_column(String(160))
    embedding: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class KbDocument(Base):
    """An uploaded knowledge-base file. The original file is kept on disk so it can be re-indexed."""

    __tablename__ = "kb_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))  # display name only, never used as a path
    file_type: Mapped[str] = mapped_column(String(20))  # pdf / txt
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="processing")  # processing / ready / failed
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # --- added in Phase 5 ---
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    page_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    audience: Mapped[str] = mapped_column(String(10), default="all", server_default="all")  # all / staff
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    embedding_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    stored_name: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)  # random name on disk
    indexed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)

    chunks: Mapped[list["KbChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="KbChunk.chunk_index"
    )
    uploader: Mapped[User] = relationship(foreign_keys=[uploaded_by])


class KbChunk(Base):
    """A passage of a document plus its embedding (float32 bytes, L2-normalised)."""

    __tablename__ = "kb_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("kb_documents.id"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    vector_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)  # unused; kept for compatibility
    # --- added in Phase 5 ---
    page_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # None for plain text files
    heading: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    embedding: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)

    document: Mapped[KbDocument] = relationship(back_populates="chunks")


class WorkflowEvent(Base):
    """Audit trail. Also feeds the workflow execution history page (Phase 7)."""

    __tablename__ = "workflow_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    step: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default="success")  # success / failed / skipped / awaiting_approval
    outcome: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(40), default="local")  # local / watsonx_orchestrate
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="events")


class WorkflowRun(Base):
    """One execution of a workflow for one ticket. `idempotency_key` is UNIQUE: the database itself refuses a
    second run for the same trigger, so double clicks, two scheduler ticks and restarts cannot duplicate work."""

    __tablename__ = "workflow_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    workflow: Mapped[str] = mapped_column(String(40), index=True)  # intake / sla_warning / sla_breach / manual_escalation
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # ticket_created / scheduler / manual / retry
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    heartbeat_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    outcome: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    ticket: Mapped[Ticket] = relationship()


class AutomationRule(Base):
    """An admin-editable rule. Conditions and action are validated JSON (see app/workflow/rules.py);
    they are data, never code."""

    __tablename__ = "automation_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # routing / priority
    name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=100)  # lower runs first; ties broken by id
    conditions_json: Mapped[str] = mapped_column(Text, default="{}")
    action_json: Mapped[str] = mapped_column(Text, default="{}")
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class SlaPolicy(Base):
    """Hours allowed to resolve a ticket, per priority. Built-in defaults apply until an admin saves a policy."""

    __tablename__ = "sla_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    priority: Mapped[str] = mapped_column(String(20), unique=True)
    resolution_hours: Mapped[int] = mapped_column(Integer)


class Approval(Base):
    """A decision only an admin may make. The workflow run is paused until it is decided."""

    __tablename__ = "approvals"
    __table_args__ = (UniqueConstraint("run_id", "action", name="uq_approval_run_action"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(30))  # ApprovalAction
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    decided_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    result: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # what actually happened after approval

    ticket: Mapped[Ticket] = relationship()
    decider: Mapped[Optional[User]] = relationship(foreign_keys=[decided_by])


class Notification(Base):
    """In-app message for ONE user. `message` is built server-side from the ticket number and title only:
    never descriptions, comments, internal notes, rule names or reasons."""

    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="uq_notification_dedupe"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    ticket_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(String(300))
    dedupe_key: Mapped[str] = mapped_column(String(160))
    read_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class IntegrationSetting(Base):
    """Status of each IBM integration. Never stores secrets (those live in .env only)."""

    __tablename__ = "integration_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_test_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    last_tested_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
