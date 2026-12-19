"""Write audit-trail rows. Phase 7 extends this into full workflow runs."""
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
) -> WorkflowEvent:
    event = WorkflowEvent(
        ticket_id=ticket_id,
        step=step,
        detail=detail,
        outcome=outcome,
        status=status,
        provider=provider,
        run_id=run_id,
    )
    db.add(event)
    return event
