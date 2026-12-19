"""A user's own in-app notifications. There is no way to read anyone else's."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import Notification, User, utcnow
from app.schemas import NotificationList, NotificationOut

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _out(n: Notification) -> NotificationOut:
    return NotificationOut(id=n.id, ticket_id=n.ticket_id, kind=n.kind, message=n.message, read=n.read_at is not None, created_at=n.created_at)


@router.get("", response_model=NotificationList)
def list_notifications(
    unread_only: bool = False, limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    mine = [Notification.user_id == user.id]
    stmt = select(Notification).where(*mine)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    items = db.scalars(stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)).all()
    unread = db.scalar(select(func.count()).where(*mine, Notification.read_at.is_(None))) or 0
    return NotificationList(items=[_out(n) for n in items], unread=unread)


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
def read_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None)).values(read_at=utcnow()))
    db.commit()


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    notification = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.user_id == user.id))
    if notification is None:  # someone else's notification looks exactly like a missing one
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    if notification.read_at is None:
        notification.read_at = utcnow()
        db.commit()
    return _out(notification)
