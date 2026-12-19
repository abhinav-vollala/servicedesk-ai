"""Public entry points of the workflow system. Everything here is safe to call repeatedly and concurrently:
the database (unique keys, compare-and-set updates) decides who wins, not in-memory flags."""
import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.enums import ApprovalStatus, RunStatus
from app.models import Approval, Ticket, User, WorkflowRun, utcnow
from app.services.events import log_event
from app.workflow import engine, sla
from app.workflow.notify import active_admin_ids, notify
from app.workflow.steps import WORKFLOWS

logger = logging.getLogger("servicedesk.workflow")


class Conflict(Exception):
    """The thing was already decided / claimed by someone else (maps to HTTP 409)."""


def enabled() -> bool:
    return get_settings().automation_enabled


# ------------------------------------------------------------------ triggers
def _run_workflow(db: Session, workflow: str, ticket_id: int, trigger: str, key: str, user_id: int | None, now: datetime | None) -> WorkflowRun | None:
    run = engine.start_run(db, workflow, ticket_id, trigger, key, user_id, now)
    if run is None:
        return None
    return engine.execute(db, run, WORKFLOWS[workflow], now)


def trigger_intake(db: Session, ticket: Ticket, trigger: str = "ticket_created", user_id: int | None = None, now: datetime | None = None) -> WorkflowRun | None:
    """Classify / prioritise / set SLA / route / notify. NEVER raises and never undoes the ticket: the ticket is
    already committed, and any failure is recorded on the run and retried later."""
    if not enabled():
        return None
    try:
        return _run_workflow(db, "intake", ticket.id, trigger, f"intake:{ticket.id}", user_id, now)
    except Exception:  # noqa: BLE001
        logger.exception("Intake workflow could not start for ticket id=%s", ticket.id)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def rerun_intake(db: Session, ticket: Ticket, user: User, now: datetime | None = None) -> WorkflowRun:
    """Staff re-run. The key embeds how many intake runs exist, so a double click yields exactly one new run."""
    if not enabled():
        raise Conflict("Automation is turned off")
    count = db.scalar(select(func.count()).select_from(WorkflowRun).where(WorkflowRun.workflow == "intake", WorkflowRun.ticket_id == ticket.id)) or 0
    run = _run_workflow(db, "intake", ticket.id, "manual", f"intake:{ticket.id}:rerun:{count}", user.id, now)
    if run is None:
        raise Conflict("Automation is already being re-run for this ticket")
    return run


def record_manual_escalation(db: Session, ticket: Ticket, user: User, reason: str, now: datetime | None = None) -> None:
    """Put a human escalation into the run history. Does NOT commit: it is part of the caller's transaction."""
    now = now or utcnow()
    key = f"manual-escalation:{ticket.id}"
    if db.scalar(select(WorkflowRun.id).where(WorkflowRun.idempotency_key == key)):
        return
    run = WorkflowRun(
        run_id=engine.new_run_id(), workflow="manual_escalation", ticket_id=ticket.id, status=RunStatus.succeeded.value,
        trigger="manual", idempotency_key=key, started_at=now, heartbeat_at=now, finished_at=now, created_by=user.id,
        outcome=f"Escalated by {user.full_name}; priority now {ticket.priority}",
    )
    db.add(run)
    log_event(db, ticket.id, "manual_escalation", detail=reason, outcome=run.outcome, run_id=run.run_id, duration_ms=0)


# ------------------------------------------------------------------ approvals
def resume_run(db: Session, run_id: str, now: datetime | None = None) -> WorkflowRun | None:
    now = now or utcnow()
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.run_id == run_id))
    if run is None or not engine.claim(db, run, (RunStatus.awaiting_approval.value,), now):
        return run
    return engine.execute(db, run, WORKFLOWS[run.workflow], now)


def decide_approval(db: Session, approval_id: int, admin: User, approve: bool, reason: str | None, now: datetime | None = None) -> Approval:
    """Approve or reject. Exactly one caller can win (compare-and-set on status == pending)."""
    now = now or utcnow()
    new_status = ApprovalStatus.approved if approve else ApprovalStatus.rejected
    won = db.execute(
        update(Approval).where(
            Approval.id == approval_id, Approval.status == ApprovalStatus.pending.value,
            (Approval.expires_at.is_(None)) | (Approval.expires_at > now),
        ).values(status=new_status.value, decided_by=admin.id, decided_at=now, reason=(reason or "").strip() or None)
    ).rowcount == 1
    db.commit()
    approval = db.get(Approval, approval_id)
    db.refresh(approval)
    if not won:
        raise Conflict(f"This approval is already {approval.status} and cannot be decided again")
    log_event(db, approval.ticket_id, "approval_decided", detail=f"approval {approval.id} {new_status.value} by user {admin.id}",
              outcome=f"Admin {new_status.value} the request", run_id=approval.run_id)
    db.commit()
    resume_run(db, approval.run_id, now)
    db.refresh(approval)
    return approval


# ------------------------------------------------------------------ manual recovery
def retry_failed_run(db: Session, run: WorkflowRun, user: User, now: datetime | None = None) -> WorkflowRun:
    """Admin recovery for a run that exhausted its attempts. Completed steps are not repeated."""
    now = now or utcnow()
    won = db.execute(
        update(WorkflowRun).where(WorkflowRun.id == run.id, WorkflowRun.status == RunStatus.failed.value)
        .values(status=RunStatus.running.value, attempt=1, next_retry_at=None, finished_at=None, heartbeat_at=now, error=None)
    ).rowcount == 1
    db.commit()
    if not won:
        raise Conflict("Only a failed run can be retried")
    db.refresh(run)
    log_event(db, run.ticket_id, "retry_requested", detail=f"by user {user.id}", outcome="Run restarted by an admin", run_id=run.run_id)
    db.commit()
    return engine.execute(db, run, WORKFLOWS[run.workflow], now)


# ------------------------------------------------------------------ the scheduler tick
def run_tick(db: Session, now: datetime | None = None) -> dict[str, int]:
    """One pass of recovery and SLA checks. Idempotent: running it again (or on two servers at once, or after
    a restart) does not repeat anything, because every action is guarded by a unique key or a compare-and-set."""
    now = now or utcnow()
    stats = {"expired": 0, "resumed": 0, "recovered": 0, "retried": 0, "warnings": 0, "breaches": 0}
    if not enabled():
        return stats

    def guarded(label: str, fn) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001 - one bad ticket must not stop the rest of the tick
            logger.exception("Scheduler: %s failed", label)
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass

    # 1. approvals nobody decided in time expire; their runs then finish as "not applied"
    for approval_id in list(db.scalars(select(Approval.id).where(Approval.status == ApprovalStatus.pending.value, Approval.expires_at.is_not(None), Approval.expires_at <= now))):
        def expire(aid=approval_id):
            won = db.execute(update(Approval).where(Approval.id == aid, Approval.status == ApprovalStatus.pending.value)
                             .values(status=ApprovalStatus.expired.value, decided_at=now, result="Expired without a decision")).rowcount == 1
            db.commit()
            if won:
                approval = db.get(Approval, aid)
                ticket = db.get(Ticket, approval.ticket_id)
                for admin_id in active_admin_ids(db):
                    notify(db, admin_id, ticket, "approval_expired", "An approval expired for", f"approval-expired:{aid}:{admin_id}")
                db.commit()
                stats["expired"] += 1
                resume_run(db, approval.run_id, now)
        guarded(f"expire approval {approval_id}", expire)

    # 2. decided approvals whose run was not resumed (e.g. the server stopped right after the decision)
    waiting = db.scalars(
        select(WorkflowRun.run_id).join(Approval, Approval.run_id == WorkflowRun.run_id)
        .where(WorkflowRun.status == RunStatus.awaiting_approval.value, Approval.status != ApprovalStatus.pending.value)
    )
    for run_id in list(waiting):
        def resume(rid=run_id):
            if resume_run(db, rid, now) is not None:
                stats["resumed"] += 1
        guarded(f"resume {run_id}", resume)

    # 3. runs that were "running" when the process died (no heartbeat for a while)
    stale_before = now - engine.STALE_AFTER
    for rid in list(db.scalars(select(WorkflowRun.id).where(WorkflowRun.status == RunStatus.running.value, WorkflowRun.heartbeat_at < stale_before))):
        def recover(pk=rid):
            run = db.get(WorkflowRun, pk)
            if run.attempt >= run.max_attempts:
                won = db.execute(update(WorkflowRun).where(WorkflowRun.id == pk, WorkflowRun.status == RunStatus.running.value)
                                 .values(status=RunStatus.failed.value, finished_at=now, error="Run stalled and ran out of attempts")).rowcount == 1
                db.commit()
                stats["recovered"] += int(won)
            elif engine.claim(db, run, (RunStatus.running.value,), now, bump_attempt=True, expect_attempt=run.attempt):
                stats["recovered"] += 1
                engine.execute(db, run, WORKFLOWS[run.workflow], now)
        guarded(f"recover run {rid}", recover)

    # 4. failed runs whose retry time has come
    for rid in list(db.scalars(select(WorkflowRun.id).where(
        WorkflowRun.status == RunStatus.failed.value, WorkflowRun.next_retry_at.is_not(None), WorkflowRun.next_retry_at <= now,
        WorkflowRun.attempt < WorkflowRun.max_attempts,
    ))):
        def retry(pk=rid):
            run = db.get(WorkflowRun, pk)
            if engine.claim(db, run, (RunStatus.failed.value,), now, bump_attempt=True, expect_attempt=run.attempt):
                stats["retried"] += 1
                engine.execute(db, run, WORKFLOWS[run.workflow], now)
        guarded(f"retry run {rid}", retry)

    # 5. SLA: breaches first, then early warnings
    for ticket_id, level in [(t.id, t.escalation_level or 0) for t in sla.due_for_breach(db, now)]:
        def breach(tid=ticket_id, lvl=level):
            run = _run_workflow(db, "sla_breach", tid, "scheduler", f"sla-breach:{tid}:{lvl + 1}", None, now)
            stats["breaches"] += int(run is not None)
        guarded(f"breach ticket {ticket_id}", breach)
    for ticket_id, level in [(t.id, t.escalation_level or 0) for t in sla.due_for_warning(db, now)]:
        def warn(tid=ticket_id, lvl=level):
            run = _run_workflow(db, "sla_warning", tid, "scheduler", f"sla-warn:{tid}:{lvl}", None, now)
            stats["warnings"] += int(run is not None)
        guarded(f"warn ticket {ticket_id}", warn)
    return stats
