"""SLA clock for resolution time.

A ticket's SLA window is   sla_started_at + hours(priority) + paused_seconds.
While the ticket is `waiting` (for the requester) the clock is paused: `sla_paused_at` is set, and when the
ticket leaves `waiting` the elapsed pause is added to `sla_paused_seconds`. That moves the due time later
by exactly the time spent waiting, so the REMAINING time after resuming equals the remaining time when it paused.

Deadlines live in the database, never in memory, so a restart loses nothing.
"""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import Priority, Status
from app.models import SlaPolicy, Ticket

# Demo defaults (not an industry standard). An admin can replace them; nothing is written until then.
DEFAULT_HOURS: dict[str, int] = {
    Priority.critical.value: 4, Priority.high.value: 8, Priority.medium.value: 24, Priority.low.value: 72,
}
MIN_HOURS, MAX_HOURS = 1, 720
WARN_FRACTION = 0.75        # warn the assignee once 75% of the window has been used
MAX_ESCALATION_LEVEL = 3    # automatic escalations stop here; the ticket simply shows as breached
TERMINAL = (Status.resolved.value, Status.closed.value)
NOT_RUNNING = TERMINAL + (Status.waiting.value,)


def policy_hours(db: Session) -> dict[str, int]:
    hours = dict(DEFAULT_HOURS)
    for row in db.scalars(select(SlaPolicy)):
        if row.priority in hours:
            hours[row.priority] = row.resolution_hours
    return hours


def hours_for(db: Session, priority: str) -> int:
    return policy_hours(db).get(priority, DEFAULT_HOURS[Priority.medium.value])


def recompute_due(db: Session, ticket: Ticket) -> None:
    """due = start + hours(current priority) + time already spent paused."""
    if ticket.sla_started_at is None:
        return
    ticket.sla_due_at = ticket.sla_started_at + timedelta(
        hours=hours_for(db, ticket.priority), seconds=ticket.sla_paused_seconds or 0
    )


def start_tracking(db: Session, ticket: Ticket, now: datetime) -> bool:
    """Begin SLA tracking (idempotent). Returns True when something changed."""
    changed = False
    if ticket.sla_started_at is None:
        ticket.sla_started_at = ticket.created_at
        changed = True
        if ticket.status == Status.waiting.value and ticket.sla_paused_at is None:
            ticket.sla_paused_at = now
    before = ticket.sla_due_at
    recompute_due(db, ticket)
    return changed or before != ticket.sla_due_at


def on_status_change(db: Session, ticket: Ticket, old: str, new: str, now: datetime) -> None:
    """Pause on entering `waiting`; on leaving it, add the exact pause to the clock (resume with the remaining time)."""
    if ticket.sla_started_at is None or old == new:
        return
    if new == Status.waiting.value and ticket.sla_paused_at is None:
        ticket.sla_paused_at = now
    elif old == Status.waiting.value and ticket.sla_paused_at is not None:
        paused = max(0.0, (now - ticket.sla_paused_at).total_seconds())
        ticket.sla_paused_seconds = (ticket.sla_paused_seconds or 0) + round(paused)
        ticket.sla_paused_at = None
        recompute_due(db, ticket)


def on_priority_change(db: Session, ticket: Ticket) -> None:
    recompute_due(db, ticket)


def restart_window(db: Session, ticket: Ticket, now: datetime) -> None:
    """After an escalation the ticket gets a fresh window at its (possibly new) priority."""
    ticket.sla_started_at = now
    ticket.sla_paused_seconds = 0
    ticket.sla_paused_at = None
    ticket.sla_warned_at = None
    recompute_due(db, ticket)


def window_seconds(ticket: Ticket) -> float:
    """Length of the current window (hours * 3600), independent of pauses."""
    return (ticket.sla_due_at - ticket.sla_started_at).total_seconds() - (ticket.sla_paused_seconds or 0)


def is_warning_due(ticket: Ticket, now: datetime) -> bool:
    if ticket.sla_due_at is None or ticket.sla_started_at is None or ticket.sla_warned_at is not None:
        return False
    used = (now - ticket.sla_started_at).total_seconds() - (ticket.sla_paused_seconds or 0)
    return now < ticket.sla_due_at and used >= WARN_FRACTION * window_seconds(ticket)


def sla_state(ticket: Ticket, now: datetime) -> dict:
    """What the UI shows. `remaining_seconds` is negative once overdue."""
    if ticket.sla_due_at is None or ticket.sla_started_at is None:
        return {"state": "untracked", "due_at": None, "remaining_seconds": None, "paused": False,
                "escalation_level": ticket.escalation_level or 0}
    base = {"due_at": ticket.sla_due_at, "escalation_level": ticket.escalation_level or 0}
    if ticket.status in TERMINAL:
        state = "missed" if ticket.sla_breached_at else "met"
        return {**base, "state": state, "remaining_seconds": None, "paused": False}
    if ticket.sla_paused_at is not None:
        # frozen: the time that was left when the clock stopped
        return {**base, "state": "paused", "remaining_seconds": round((ticket.sla_due_at - ticket.sla_paused_at).total_seconds()), "paused": True}
    remaining = (ticket.sla_due_at - now).total_seconds()
    if remaining <= 0:
        state = "breached"
    elif is_warning_due(ticket, now) or ticket.sla_warned_at is not None:
        state = "at_risk"
    else:
        state = "on_track"
    return {**base, "state": state, "remaining_seconds": round(remaining), "paused": False}


def due_for_breach(db: Session, now: datetime) -> list[Ticket]:
    return list(db.scalars(
        select(Ticket).where(
            Ticket.sla_due_at.is_not(None), Ticket.sla_due_at <= now, Ticket.sla_paused_at.is_(None),
            Ticket.status.not_in(NOT_RUNNING), Ticket.escalation_level < MAX_ESCALATION_LEVEL,
        ).order_by(Ticket.sla_due_at, Ticket.id)
    ))


def due_for_warning(db: Session, now: datetime) -> list[Ticket]:
    candidates = db.scalars(
        select(Ticket).where(
            Ticket.sla_due_at.is_not(None), Ticket.sla_due_at > now, Ticket.sla_warned_at.is_(None),
            Ticket.sla_paused_at.is_(None), Ticket.status.not_in(NOT_RUNNING),
        ).order_by(Ticket.sla_due_at, Ticket.id)
    )
    return [t for t in candidates if is_warning_due(t, now)]
