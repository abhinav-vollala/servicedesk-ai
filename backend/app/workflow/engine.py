"""A small, explicit workflow engine: a workflow is a fixed list of named steps.

Safety properties (each is covered by tests):
* Duplicate protection: `workflow_runs.idempotency_key` is UNIQUE, so the database refuses a second run for
  the same trigger. Every state change of a run (retry, resume, recovery) is a compare-and-set UPDATE whose
  `rowcount` says whether THIS caller won.
* Atomic steps: a step's changes and its audit event are committed together, or rolled back together.
* Resumable: completed steps are recorded as events under the run id and are skipped when the run is
  re-executed (after a failure, an approval, or a crash).
* Failures are contained: an exception is recorded (event + run.error), retried with growing delays, and never
  propagates to the caller.
"""
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.enums import RunStatus
from app.models import Ticket, WorkflowEvent, WorkflowRun, utcnow
from app.services.events import log_event

logger = logging.getLogger("servicedesk.workflow")

RETRY_DELAY_SECONDS = (60, 120, 240)  # after attempt 1, 2, 3
STALE_AFTER = timedelta(minutes=2)    # a run "running" with no heartbeat for this long is presumed crashed
ERROR_MAX = 400


@dataclass
class StepResult:
    status: str = "success"   # success / skipped
    outcome: str = ""
    detail: str = ""
    halt: bool = False        # stop the workflow here and mark the run cancelled (e.g. approval rejected)


class AwaitApproval(Exception):
    """Raised by a step that needs an admin decision before it may change anything."""

    def __init__(self, action: str, payload: dict, summary: str):
        super().__init__(summary)
        self.action, self.payload, self.summary = action, payload, summary


@dataclass
class StepCtx:
    run: WorkflowRun
    ticket: Ticket
    now: datetime


@dataclass
class Step:
    name: str
    fn: Callable[[Session, StepCtx], StepResult]


def new_run_id() -> str:
    return uuid.uuid4().hex


def start_run(
    db: Session, workflow: str, ticket_id: int, trigger: str, key: str, user_id: int | None = None,
    now: datetime | None = None,
) -> WorkflowRun | None:
    """Create a run, or return None if this idempotency key was already used (a duplicate).

    The UNIQUE index decides, not a check-then-insert, so it holds under concurrency."""
    now = now or utcnow()
    run = WorkflowRun(
        run_id=new_run_id(), workflow=workflow, ticket_id=ticket_id, trigger=trigger, idempotency_key=key,
        status=RunStatus.running.value, started_at=now, heartbeat_at=now, created_by=user_id,
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    return run


def claim(
    db: Session, run: WorkflowRun, from_statuses: tuple[str, ...], now: datetime, *, bump_attempt: bool = False,
    expect_attempt: int | None = None,
) -> bool:
    """Compare-and-set: move a run to `running` only if it is still in one of `from_statuses`."""
    values: dict = {"status": RunStatus.running.value, "heartbeat_at": now, "next_retry_at": None, "finished_at": None}
    if bump_attempt:
        values["attempt"] = WorkflowRun.attempt + 1
    conditions = [WorkflowRun.id == run.id, WorkflowRun.status.in_(from_statuses)]
    if expect_attempt is not None:
        conditions.append(WorkflowRun.attempt == expect_attempt)
    won = db.execute(update(WorkflowRun).where(*conditions).values(**values)).rowcount == 1
    db.commit()
    if won:
        db.refresh(run)
    return won


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _finish(db: Session, run: WorkflowRun, status: str, now: datetime, outcome: str = "", error: str | None = None) -> None:
    run.status = status
    run.finished_at = now
    run.heartbeat_at = now
    run.next_retry_at = None
    if outcome:
        run.outcome = outcome[:500]
    if error is not None:
        run.error = error
    db.commit()


def _record_failure(db: Session, run: WorkflowRun, step: Step, exc: Exception, now: datetime, started: float) -> None:
    db.rollback()
    message = f"{type(exc).__name__}: {exc}"[:ERROR_MAX]
    logger.warning("Workflow %s run %s step %s failed (attempt %s): %s", run.workflow, run.run_id, step.name, run.attempt, message)
    log_event(db, run.ticket_id, step.name, detail=f"attempt {run.attempt}: {message}", outcome="Step failed",
              status="failed", run_id=run.run_id, duration_ms=_ms(started))
    run.status = RunStatus.failed.value
    run.error = message
    run.heartbeat_at = now
    if run.attempt < run.max_attempts:
        delay = RETRY_DELAY_SECONDS[min(run.attempt, len(RETRY_DELAY_SECONDS)) - 1]
        run.next_retry_at = now + timedelta(seconds=delay)
    else:
        run.next_retry_at = None  # out of attempts: needs a person (admin "retry")
        run.finished_at = now
    db.commit()


def _park_for_approval(db: Session, run: WorkflowRun, step: Step, wait: AwaitApproval, now: datetime, started: float) -> None:
    from app.models import Approval  # local import keeps the module header small
    from app.workflow.notify import active_admin_ids, notify
    import json

    db.rollback()
    exists = db.scalar(select(Approval.id).where(Approval.run_id == run.run_id, Approval.action == wait.action))
    if not exists:
        db.add(Approval(
            run_id=run.run_id, ticket_id=run.ticket_id, action=wait.action, payload_json=json.dumps(wait.payload),
            summary=wait.summary[:500], requested_at=now, expires_at=now + timedelta(hours=APPROVAL_TTL_HOURS),
        ))
        log_event(db, run.ticket_id, step.name, detail=wait.summary, outcome="Waiting for admin approval",
                  status="awaiting_approval", run_id=run.run_id, duration_ms=_ms(started))
        ticket = db.get(Ticket, run.ticket_id)
        for admin_id in active_admin_ids(db):
            notify(db, admin_id, ticket, "approval_needed", "Approval needed for", f"approval:{run.run_id}:{wait.action}")
    run.status = RunStatus.awaiting_approval.value
    run.heartbeat_at = now
    db.commit()


APPROVAL_TTL_HOURS = 48


def execute(db: Session, run: WorkflowRun, steps: list[Step], now: datetime | None = None) -> WorkflowRun:
    """Run the remaining steps of a run that THIS caller has claimed (status `running`). Never raises."""
    now = now or utcnow()
    try:
        done = set(db.scalars(
            select(WorkflowEvent.step).where(WorkflowEvent.run_id == run.run_id, WorkflowEvent.status.in_(("success", "skipped")))
        ))
        outcomes: list[str] = []
        for step in steps:
            if step.name in done:
                continue
            started = time.perf_counter()
            try:
                ticket = db.get(Ticket, run.ticket_id)
                if ticket is None:
                    raise LookupError("ticket no longer exists")
                db.refresh(ticket)
                result = step.fn(db, StepCtx(run=run, ticket=ticket, now=now))
                run.heartbeat_at = now
                log_event(db, run.ticket_id, step.name, detail=result.detail, outcome=result.outcome,
                          status=result.status, run_id=run.run_id, duration_ms=_ms(started))
                db.commit()  # the step's changes and its audit event land together
            except AwaitApproval as wait:
                _park_for_approval(db, run, step, wait, now, started)
                return run
            except Exception as exc:  # noqa: BLE001 - contained and recorded; callers must never see it
                _record_failure(db, run, step, exc, now, started)
                return run
            if result.outcome:
                outcomes.append(result.outcome)
            if result.halt:
                _finish(db, run, RunStatus.cancelled.value, now, outcome=result.outcome)
                return run
        _finish(db, run, RunStatus.succeeded.value, now, outcome="; ".join(outcomes), error="")
    except Exception:  # noqa: BLE001
        logger.exception("Workflow engine error on run %s", getattr(run, "run_id", "?"))
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    return run
