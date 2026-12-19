import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import get_current_user, require_roles
from app.enums import PRIORITY_ORDER, Category, FieldSource, Priority, Role, Status
from app.models import Ticket, TicketComment, User
from app.schemas import (
    CommentCreate,
    CommentOut,
    EscalateRequest,
    TicketCreate,
    SlaOut,
    TicketDetail,
    TicketList,
    TicketOut,
    TicketStats,
    TicketUpdate,
)
from app.services.events import log_event
from app.workflow import service as workflow
from app.workflow import sla

logger = logging.getLogger("servicedesk.tickets")
router = APIRouter(prefix="/api/tickets", tags=["tickets"])

staff_only = require_roles(Role.agent, Role.admin)


def _visibility(user: User):
    """The RBAC rule for reading tickets, expressed as an SQL condition (or None = no limit)."""
    if user.role == Role.employee:
        return Ticket.requester_id == user.id
    if user.role == Role.agent:
        return or_(Ticket.assignee_id == user.id, Ticket.assignee_id.is_(None))
    return None  # admin sees everything


def _get_visible_ticket(db: Session, user: User, ticket_id: int) -> Ticket:
    stmt = (
        select(Ticket)
        .options(joinedload(Ticket.requester), joinedload(Ticket.assignee))
        .where(Ticket.id == ticket_id)
    )
    condition = _visibility(user)
    if condition is not None:
        stmt = stmt.where(condition)
    ticket = db.scalars(stmt).first()
    if not ticket:
        # 404 (not 403) so users cannot discover which ticket ids exist.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return ticket


def _detail(ticket: Ticket, user: User) -> TicketDetail:
    detail = TicketDetail.model_validate(ticket)
    if user.role == Role.employee:  # internal agent notes (and the staff resolution note) are hidden from employees
        detail.comments = [c for c in detail.comments if not c.is_internal]
        detail.resolution_note = None
    else:
        detail.sla = SlaOut(**sla.sla_state(ticket, datetime.now(timezone.utc)))
    return detail


@router.post("", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: TicketCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    ticket = Ticket(
        requester_id=user.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        category=payload.category.value,
        # An employee who picked a real category made a decision; "Other" means "not decided".
        category_source=(FieldSource.human if payload.category != Category.other else FieldSource.default).value,
    )
    db.add(ticket)
    db.flush()  # assigns ticket.id so we can build the human-friendly number
    ticket.ticket_number = f"TKT-{ticket.id:04d}"
    log_event(db, ticket.id, "ticket_created", detail=f"Created by user {user.id}", outcome="Ticket opened")
    db.commit()
    workflow.trigger_intake(db, ticket)  # never raises: a workflow failure cannot undo or block the ticket
    db.refresh(ticket)
    logger.info("Ticket %s created by user id=%s", ticket.ticket_number, user.id)
    return ticket


@router.get("", response_model=TicketList)
def list_tickets(
    status_: Status | None = Query(default=None, alias="status"),
    priority: Priority | None = None,
    category: Category | None = None,
    assignee_id: int | None = None,
    q: str | None = Query(default=None, max_length=100, description="Search title and description"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conditions = []
    visibility = _visibility(user)
    if visibility is not None:
        conditions.append(visibility)
    if status_:
        conditions.append(Ticket.status == status_.value)
    if priority:
        conditions.append(Ticket.priority == priority.value)
    if category:
        conditions.append(Ticket.category == category.value)
    if assignee_id is not None:
        conditions.append(Ticket.assignee_id == assignee_id)
    if q:
        needle = q.lower()
        conditions.append(
            or_(
                func.lower(Ticket.title).contains(needle, autoescape=True),
                func.lower(Ticket.description).contains(needle, autoescape=True),
                func.lower(Ticket.ticket_number).contains(needle, autoescape=True),
            )
        )

    total = db.scalar(select(func.count()).select_from(Ticket).where(*conditions)) or 0
    stmt = (
        select(Ticket)
        .options(joinedload(Ticket.requester), joinedload(Ticket.assignee))
        .where(*conditions)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = db.scalars(stmt).all()
    return TicketList(items=items, total=total, limit=limit, offset=offset)


@router.get("/stats", response_model=TicketStats)
def ticket_stats(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Counts for the dashboards. Declared before /{ticket_id} so "stats" is not read as an id."""
    visibility = _visibility(user)
    where = [] if visibility is None else [visibility]

    def grouped(column, all_values) -> dict[str, int]:
        rows = dict(db.execute(select(column, func.count()).where(*where).group_by(column)).all())
        return {str(v): rows.get(str(v), 0) for v in all_values}  # zero-fill so the UI is stable

    by_status = grouped(Ticket.status, Status)
    by_priority = grouped(Ticket.priority, Priority)
    by_category = grouped(Ticket.category, Category)
    total = sum(by_status.values())
    resolved = by_status[Status.resolved] + by_status[Status.closed]

    open_urgent = db.scalar(
        select(func.count()).where(
            *where,
            Ticket.status.not_in([Status.resolved.value, Status.closed.value]),
            Ticket.priority.in_([Priority.critical.value, Priority.high.value]),
        )
    )
    escalated = db.scalar(select(func.count()).where(*where, Ticket.escalated.is_(True)))
    unassigned = db.scalar(
        select(func.count()).where(
            *where, Ticket.assignee_id.is_(None),
            Ticket.status.not_in([Status.resolved.value, Status.closed.value]),
        )
    )
    # SLA counters are an internal measure: staff see them, employees get zeros.
    sla_breached = sla_at_risk = 0
    if user.role != Role.employee:
        live = [*where, Ticket.status.not_in([Status.resolved.value, Status.closed.value])]
        sla_breached = db.scalar(select(func.count()).where(*live, Ticket.sla_breached_at.is_not(None))) or 0
        sla_at_risk = db.scalar(select(func.count()).where(*live, Ticket.sla_warned_at.is_not(None), Ticket.sla_breached_at.is_(None))) or 0
    spans = db.execute(
        select(Ticket.created_at, Ticket.resolved_at).where(*where, Ticket.resolved_at.is_not(None))
    ).all()
    avg_hours = (
        round(sum((end - start).total_seconds() for start, end in spans) / len(spans) / 3600, 1)
        if spans else None
    )
    return TicketStats(
        total=total, open=total - resolved, resolved=resolved, escalated=escalated or 0,
        unassigned=unassigned or 0, critical_or_high_open=open_urgent or 0,
        avg_resolution_hours=avg_hours, by_status=by_status, by_priority=by_priority,
        by_category=by_category, sla_breached=sla_breached, sla_at_risk=sla_at_risk,
    )


@router.get("/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _detail(_get_visible_ticket(db, user, ticket_id), user)


@router.patch("/{ticket_id}", response_model=TicketOut)
def update_ticket(
    ticket_id: int, payload: TicketUpdate, db: Session = Depends(get_db), user: User = Depends(staff_only)
):
    ticket = _get_visible_ticket(db, user, ticket_id)
    changes = payload.model_dump(exclude_unset=True)

    if "assignee_id" in changes:
        new_id = changes["assignee_id"]
        if new_id is not None:
            assignee = db.get(User, new_id)
            if not assignee or not assignee.is_active or assignee.role != Role.agent:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Assignee must be an active agent")
        if user.role == Role.agent and new_id not in (None, user.id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Agents can only assign tickets to themselves")
        if new_id != ticket.assignee_id:
            log_event(
                db, ticket.id, "assignment_changed",
                detail=f"{ticket.assignee_id} -> {new_id} by user {user.id}",
                outcome="Unassigned" if new_id is None else f"Assigned to user {new_id}",
            )
            ticket.assignee_id = new_id
        ticket.assignee_source = FieldSource.human.value  # a person decided (even to unassign): automation keeps out

    # Non-nullable fields: an explicit null is simply ignored.
    if changes.get("status") is not None and changes["status"] != ticket.status:
        new_status = changes["status"]
        log_event(
            db, ticket.id, "status_changed",
            detail=f"{ticket.status} -> {new_status} by user {user.id}", outcome=f"Status is now {new_status}",
        )
        old_status = ticket.status
        ticket.status = new_status.value
        sla.on_status_change(db, ticket, old_status, new_status.value, datetime.now(timezone.utc))  # pause/resume the clock
        if new_status in (Status.resolved, Status.closed):
            ticket.resolved_at = ticket.resolved_at or datetime.now(timezone.utc)
        else:
            ticket.resolved_at = None  # reopened
    if changes.get("priority") is not None and changes["priority"] != ticket.priority:
        log_event(
            db, ticket.id, "priority_changed",
            detail=f"{ticket.priority} -> {changes['priority']} by user {user.id}",
            outcome=f"Priority is now {changes['priority']}",
        )
        ticket.priority = changes["priority"].value
        sla.on_priority_change(db, ticket)
    if changes.get("priority") is not None:
        ticket.priority_source = FieldSource.human.value
    if changes.get("category") is not None and changes["category"] != ticket.category:
        ticket.category = changes["category"].value
    if changes.get("category") is not None:
        ticket.category_source = FieldSource.human.value
    if "resolution_note" in changes:
        note = (changes["resolution_note"] or "").strip() or None
        if note and ticket.status not in (Status.resolved.value, Status.closed.value):
            db.rollback()  # discard the other changes of this request too: it is all-or-nothing
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "A resolution note can only be set on a resolved or closed ticket")
        if note != ticket.resolution_note:
            log_event(db, ticket.id, "resolution_note_set", detail=f"by user {user.id}", outcome="Resolution note updated")
            ticket.resolution_note = note

    db.commit()
    db.refresh(ticket)
    return ticket


@router.post("/{ticket_id}/escalate", response_model=TicketOut)
def escalate_ticket(
    ticket_id: int, payload: EscalateRequest, db: Session = Depends(get_db), user: User = Depends(staff_only)
):
    ticket = _get_visible_ticket(db, user, ticket_id)
    if ticket.escalated:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ticket is already escalated")
    # Bump priority one level (capped at Critical).
    index = PRIORITY_ORDER.index(Priority(ticket.priority))
    ticket.priority = PRIORITY_ORDER[min(index + 1, len(PRIORITY_ORDER) - 1)].value
    ticket.escalated = True
    ticket.priority_source = FieldSource.human.value
    ticket.escalation_level = max(ticket.escalation_level or 0, 1)
    sla.on_priority_change(db, ticket)
    db.add(TicketComment(ticket_id=ticket.id, author_id=user.id, body=f"Escalated: {payload.reason}", is_internal=True))
    log_event(db, ticket.id, "escalated", detail=payload.reason, outcome=f"Escalated; priority now {ticket.priority}")
    workflow.record_manual_escalation(db, ticket, user, payload.reason)  # appears in the workflow history, same transaction
    db.commit()
    db.refresh(ticket)
    logger.info("Ticket %s escalated by user id=%s", ticket.ticket_number, user.id)
    return ticket


@router.post("/{ticket_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
def add_comment(
    ticket_id: int, payload: CommentCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    ticket = _get_visible_ticket(db, user, ticket_id)
    # Employees can never write internal notes, whatever the request says.
    is_internal = payload.is_internal and user.role != Role.employee
    comment = TicketComment(ticket_id=ticket.id, author_id=user.id, body=payload.body.strip(), is_internal=is_internal)
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return comment
