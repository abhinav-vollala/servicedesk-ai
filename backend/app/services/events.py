"""Write audit-trail rows. Workflow runs (Phase 7) pass run_id and duration_ms."""
from sqlalchemy.orm import Session

from app.models import WorkflowEvent


def log_event(
    db: Session,
    ticket_id: int,
    step: str,
    detail: str = "",
    outcome: str = "",
    status: str = "success",
    provider: str = "local",
    run_id: str | None = None,
    duration_ms: int | None = None,
) -> WorkflowEvent:
    event = WorkflowEvent(
        ticket_id=ticket_id,
        step=step,
        detail=detail,
        outcome=outcome,
        status=status,
        provider=provider,
        run_id=run_id,
        duration_ms=duration_ms,
    )
    db.add(event)
    return event
