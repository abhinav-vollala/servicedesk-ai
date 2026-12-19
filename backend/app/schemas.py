"""Pydantic schemas: what the API accepts and returns. Validation happens here."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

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


class TicketDetail(TicketOut):
    comments: list[CommentOut]


class TicketStats(BaseModel):
    """Dashboard numbers, already limited to the tickets the caller is allowed to see."""

    total: int
    open: int  # anything not resolved/closed
    resolved: int  # resolved + closed
    escalated: int
    unassigned: int
    critical_or_high_open: int
    avg_resolution_hours: float | None
    by_status: dict[str, int]
    by_priority: dict[str, int]
    by_category: dict[str, int]


class TicketList(BaseModel):
    items: list[TicketOut]
    total: int
    limit: int
    offset: int
