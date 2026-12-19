"""Pydantic schemas: what the API accepts and returns. Validation happens here."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.enums import Category, Priority, Role, Status


# ---------- Users / auth ----------
class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    email: str


class UserOut(UserBrief):
    department: str
    role: Role
    is_active: bool
    created_at: datetime


def _check_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(value.encode("utf-8")) > 72:  # bcrypt only uses the first 72 bytes
        raise ValueError("Password must be at most 72 bytes")
    return value


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    department: str = Field(default="", max_length=120)
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return _check_password(value)


class AdminCreateUser(RegisterRequest):
    role: Role = Role.employee


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    role: Role | None = None
    is_active: bool | None = None


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------- Tickets ----------
class TicketCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=5000)
    category: Category = Category.other


class TicketUpdate(BaseModel):
    """All fields optional. Only the fields the client actually sends are changed."""

    status: Status | None = None
    priority: Priority | None = None
    category: Category | None = None
    assignee_id: int | None = None  # send null to unassign
    resolution_note: str | None = Field(default=None, max_length=2000)  # only for resolved/closed tickets


class EscalateRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    is_internal: bool = False


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    author: UserBrief
    body: str
    is_internal: bool
    created_at: datetime


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_number: str | None
    title: str
    description: str
    category: Category
    priority: Priority
    status: Status
    escalated: bool
    ai_summary: str | None
    suggested_resolution: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    requester: UserBrief
    assignee: UserBrief | None


class SlaOut(BaseModel):
    """SLA clock for staff. Employees never receive it (the router leaves it null)."""
    state: str  # untracked / on_track / at_risk / breached / paused / met / missed
    due_at: datetime | None = None
    remaining_seconds: int | None = None  # negative once overdue; frozen while paused
    paused: bool = False
    escalation_level: int = 0


class TicketDetail(TicketOut):
    comments: list[CommentOut]
    resolution_note: str | None = None  # blanked for employees by the router
    sla: SlaOut | None = None  # staff only


class TicketStats(BaseModel):
    """Dashboard numbers, already limited to the tickets the caller is allowed to see."""

    total: int
    open: int  # anything not resolved/closed
    resolved: int  # resolved + closed
    escalated: int
    unassigned: int
    critical_or_high_open: int
    avg_resolution_hours: float | None
    sla_breached: int = 0  # staff only (0 for employees)
    sla_at_risk: int = 0
    by_status: dict[str, int]
    by_priority: dict[str, int]
    by_category: dict[str, int]


class TicketList(BaseModel):
    items: list[TicketOut]
    total: int
    limit: int
    offset: int


# ---------- Knowledge base ----------
Audience = Literal["all", "staff"]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    filename: str
    file_type: str
    size_bytes: int
    page_count: int | None
    chunk_count: int
    audience: Audience
    status: str
    error: str | None
    embedding_model: str | None
    uploader: UserBrief
    created_at: datetime
    indexed_at: datetime | None
    stale: bool = False  # indexed with a different embedder than the active one -> needs re-indexing


class DocumentUpdate(BaseModel):
    audience: Audience


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    chunk_index: int
    page_number: int | None
    heading: str | None
    text: str


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchHit(BaseModel):
    chunk_id: int
    document_id: int
    document_name: str
    page_number: int | None
    heading: str | None
    score: float
    above_threshold: bool
    audience: Audience
    text: str


class ReindexSummary(BaseModel):
    reindexed: int
    failed: list[str]


# ---------- Chat ----------
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: int | None = None

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message cannot be empty")
        return value.strip()


class CitationOut(BaseModel):
    n: int
    chunk_id: int
    document_id: int
    document_name: str
    page_number: int | None
    snippet: str
    score: float


class PointOut(BaseModel):
    """One statement of an answer and the citation numbers that support it."""

    text: str
    citations: list[int]


class AiInfo(BaseModel):
    mode: str
    mode_label: str
    embedder: str
    embedder_kind: str
    generator: str
    generator_kind: str


class ChatResponse(BaseModel):
    conversation_id: int
    message_id: int
    type: Literal["answer", "no_answer", "clarification"]
    answer: str
    points: list[PointOut]
    citations: list[CitationOut]
    category: Category
    category_confidence: float
    follow_up: str | None
    context_used: bool = False  # True when the previous question was used to understand this one
    ai: AiInfo


class ChatMessageOut(BaseModel):
    id: int
    sender: Literal["user", "assistant"]
    content: str
    type: str | None = None
    points: list[PointOut] = []
    citations: list[CitationOut] = []
    created_at: datetime


class ConversationOut(BaseModel):
    id: int
    status: str
    ticket_id: int | None = None
    messages: list[ChatMessageOut]


# ---------- Agent Assist (Phase 6) ----------
class TriageOut(BaseModel):
    category: Category
    category_confidence: float
    category_confident: bool
    category_explanation: str
    priority: Priority
    priority_confidence: float
    priority_confident: bool
    priority_explanation: str


class KbSuggestionOut(BaseModel):
    found: bool
    message: str
    steps: list[PointOut]
    articles: list[CitationOut]


class SimilarTicketOut(BaseModel):
    """Deliberately has NO requester, assignee, email, phone or comment fields."""

    ticket_number: str | None
    title: str
    category: str
    resolution: str
    score: float
    resolved_at: datetime | None


class SuggestionOut(BaseModel):
    id: int
    kind: str
    status: str
    draft_text: str
    edited_text: str | None
    rejection_reason: str | None
    citations: list[CitationOut]
    grounded: bool
    note: str
    confidence: float | None
    regenerated_from: int | None
    published_comment_id: int | None
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by: UserBrief | None


class AssistBundle(BaseModel):
    ticket_id: int
    summary: str
    triage: TriageOut
    kb: KbSuggestionOut
    similar: list[SimilarTicketOut]
    suggestions: list[SuggestionOut]
    ai: AiInfo


class ReplyRequest(BaseModel):
    hint: str | None = Field(default=None, max_length=300)  # extra detail used only to refine the KB search
    tone: Literal["standard", "concise"] = "standard"


class ApproveRequest(BaseModel):
    text: str | None = Field(default=None, max_length=5000)  # the final (possibly edited) wording

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("The reply cannot be empty")
        return value


class RejectRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ApplyTriageRequest(BaseModel):
    apply_category: bool = False
    apply_priority: bool = False


class TicketFromChatRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    category: Category | None = None


# ---------- Phase 7: workflow automation ----------
class RunStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step: str
    status: str
    outcome: str
    detail: str
    duration_ms: int | None
    created_at: datetime


class RunOut(BaseModel):
    run_id: str
    workflow: str
    ticket_id: int
    ticket_number: str | None
    ticket_title: str
    status: str
    trigger: str
    attempt: int
    max_attempts: int
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    outcome: str
    next_retry_at: datetime | None
    error: str | None = None  # admins only


class RunDetail(RunOut):
    steps: list[RunStepOut]


class RunList(BaseModel):
    items: list[RunOut]
    total: int
    limit: int
    offset: int


class ApprovalOut(BaseModel):
    id: int
    run_id: str
    ticket_id: int
    ticket_number: str | None
    ticket_title: str
    action: str
    summary: str
    status: str
    requested_at: datetime
    expires_at: datetime | None
    decided_by: UserBrief | None
    decided_at: datetime | None
    reason: str | None
    result: str | None


class ApprovalDecision(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class RejectDecision(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class TickResult(BaseModel):
    expired: int
    resumed: int
    recovered: int
    retried: int
    warnings: int
    breaches: int


class RuleIn(BaseModel):
    kind: Literal["routing", "priority"]
    name: str = Field(min_length=2, max_length=120)
    enabled: bool = True
    position: int = Field(default=100, ge=0, le=100000)
    conditions: dict = Field(default_factory=dict)
    action: dict

    @model_validator(mode="after")
    def validate_rule(self):
        from app.workflow.rules import Conditions, parse_action

        self.conditions = Conditions.model_validate(self.conditions).model_dump(mode="json")
        self.action = parse_action(self.kind, self.action).model_dump(mode="json", exclude_none=True)
        return self


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    enabled: bool | None = None
    position: int | None = Field(default=None, ge=0, le=100000)
    conditions: dict | None = None
    action: dict | None = None


class RuleOut(BaseModel):
    id: int
    kind: str
    name: str
    enabled: bool
    position: int
    conditions: dict
    action: dict
    created_at: datetime
    updated_at: datetime


class SlaPolicyOut(BaseModel):
    hours: dict[str, int]
    defaults: dict[str, int]
    customised: bool


class SlaPolicyIn(BaseModel):
    hours: dict[str, int]

    @field_validator("hours")
    @classmethod
    def check_hours(cls, value: dict[str, int]) -> dict[str, int]:
        if set(value) != {p.value for p in Priority}:
            raise ValueError("Give hours for exactly Critical, High, Medium and Low")
        for priority, hours in value.items():
            if not 1 <= hours <= 720:
                raise ValueError(f"{priority}: hours must be between 1 and 720")
        order = [value[p.value] for p in (Priority.critical, Priority.high, Priority.medium, Priority.low)]
        if order != sorted(order):
            raise ValueError("A higher priority cannot have a longer SLA than a lower one")
        return value


class NotificationOut(BaseModel):
    id: int
    ticket_id: int | None
    kind: str
    message: str
    read: bool
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int
