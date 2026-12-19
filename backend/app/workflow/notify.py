"""In-app notifications. Private by construction: every row belongs to ONE user, and the text is built here
from the ticket number and title only. Descriptions, comments, internal notes, rule names and approval
reasons are never put into a notification.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import Role
from app.models import Notification, Ticket, User


def _line(ticket: Ticket) -> str:
    return f"{ticket.ticket_number or ticket.id}: {ticket.title}"[:240]


def notify(db: Session, user_id: int, ticket: Ticket | None, kind: str, text: str, dedupe_key: str) -> bool:
    """Create a notification once per (user, dedupe_key). Returns False when it already existed.

    The caller commits. The unique constraint on (user_id, dedupe_key) is the final guard if two workers race."""
    exists = db.scalar(select(Notification.id).where(Notification.user_id == user_id, Notification.dedupe_key == dedupe_key))
    if exists:
        return False
    message = f"{text} {_line(ticket)}" if ticket is not None else text
    db.add(Notification(user_id=user_id, ticket_id=ticket.id if ticket else None, kind=kind,
                        message=message[:300], dedupe_key=dedupe_key))
    return True


def active_admin_ids(db: Session) -> list[int]:
    return list(db.scalars(select(User.id).where(User.role == Role.admin.value, User.is_active.is_(True)).order_by(User.id)))
