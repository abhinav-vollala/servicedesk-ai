"""Workflow history, approvals and manual controls.

* Runs and the per-ticket re-run: staff (agents only see runs of tickets they may see).
* Approvals, retry and the manual SLA check: admins only.
Employees get 403 on everything here: workflow data contains internal decisions.
"""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user, require_roles
from app.enums import Role
from app.models import Approval, Ticket, User, WorkflowEvent, WorkflowRun
from app.routers.tickets import _get_visible_ticket, _visibility
from app.schemas import (
    ApprovalDecision, ApprovalOut, RejectDecision, RunDetail, RunList, RunOut, RunStepOut, TickResult, UserBrief,
)
from app.workflow import service

logger = logging.getLogger("servicedesk.workflow")
router = APIRouter(prefix="/api", tags=["workflow"])
staff_only = require_roles(Role.agent, Role.admin)
admin_only = require_roles(Role.admin)


def _run_out(run: WorkflowRun, ticket: Ticket, user: User) -> dict:
    duration = int((run.finished_at - run.started_at).total_seconds() * 1000) if run.finished_at else None
    return dict(
        run_id=run.run_id, workflow=run.workflow, ticket_id=run.ticket_id, ticket_number=ticket.ticket_number,
        ticket_title=ticket.title, status=run.status, trigger=run.trigger, attempt=run.attempt,
        max_attempts=run.max_attempts, started_at=run.started_at, finished_at=run.finished_at, duration_ms=duration,
        outcome=run.outcome or "", next_retry_at=run.next_retry_at,
        error=run.error if user.role == Role.admin else None,  # error text can name internals: admins only
    )


def _detail(db: Session, run: WorkflowRun, user: User) -> RunDetail:
    ticket = db.get(Ticket, run.ticket_id)
    events = db.scalars(select(WorkflowEvent).where(WorkflowEvent.run_id == run.run_id).order_by(WorkflowEvent.id)).all()
    return RunDetail(**_run_out(run, ticket, user), steps=[RunStepOut.model_validate(e) for e in events])


def _visible_run(db: Session, user: User, run_id: str) -> WorkflowRun:
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.run_id == run_id))
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    _get_visible_ticket(db, user, run.ticket_id)  # 404 when the caller may not see the ticket
    return run


@router.get("/workflow/runs", response_model=RunList)
def list_runs(
    workflow: str | None = None, run_status: str | None = Query(default=None, alias="status"), ticket_id: int | None = None,
    limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), user: User = Depends(staff_only),
):
    conditions = []
    visibility = _visibility(user)
    if visibility is not None:
        conditions.append(visibility)
    if workflow:
        conditions.append(WorkflowRun.workflow == workflow)
    if run_status:
        conditions.append(WorkflowRun.status == run_status)
    if ticket_id is not None:
        conditions.append(WorkflowRun.ticket_id == ticket_id)
    base = select(WorkflowRun, Ticket).join(Ticket, Ticket.id == WorkflowRun.ticket_id).where(*conditions)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(base.order_by(WorkflowRun.started_at.desc(), WorkflowRun.id.desc()).limit(limit).offset(offset)).all()
    return RunList(items=[RunOut(**_run_out(r, t, user)) for r, t in rows], total=total, limit=limit, offset=offset)


@router.get("/workflow/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: str, db: Session = Depends(get_db), user: User = Depends(staff_only)):
    return _detail(db, _visible_run(db, user, run_id), user)


@router.post("/workflow/runs/{run_id}/retry", response_model=RunDetail)
def retry_run(run_id: str, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    run = _visible_run(db, user, run_id)
    try:
        service.retry_failed_run(db, run, user)
    except service.Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.refresh(run)
    return _detail(db, run, user)


@router.post("/workflow/sla-check", response_model=TickResult)
def sla_check_now(db: Session = Depends(get_db), user: User = Depends(admin_only)):
    """Run one scheduler pass right now (the scheduler does the same every minute)."""
    return TickResult(**service.run_tick(db))


@router.post("/tickets/{ticket_id}/automation/run", response_model=RunDetail, status_code=status.HTTP_201_CREATED)
def rerun_automation(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(staff_only)):
    """Re-run the intake workflow. It never overrides what a person set, and double clicks make one run."""
    ticket = _get_visible_ticket(db, user, ticket_id)
    try:
        run = service.rerun_intake(db, ticket, user)
    except service.Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _detail(db, run, user)


# ------------------------------------------------------------------ approvals (admin)
def _approval_out(db: Session, a: Approval) -> ApprovalOut:
    ticket = db.get(Ticket, a.ticket_id)
    return ApprovalOut(
        id=a.id, run_id=a.run_id, ticket_id=a.ticket_id, ticket_number=ticket.ticket_number, ticket_title=ticket.title,
        action=a.action, summary=a.summary, status=a.status, requested_at=a.requested_at, expires_at=a.expires_at,
        decided_by=UserBrief.model_validate(a.decider) if a.decider else None, decided_at=a.decided_at,
        reason=a.reason, result=a.result,
    )


@router.get("/workflow/approvals", response_model=list[ApprovalOut])
def list_approvals(
    approval_status: str | None = Query(default=None, alias="status"), limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db), user: User = Depends(admin_only),
):
    stmt = select(Approval).order_by(Approval.requested_at.desc(), Approval.id.desc()).limit(limit)
    if approval_status:
        stmt = stmt.where(Approval.status == approval_status)
    return [_approval_out(db, a) for a in db.scalars(stmt)]


def _decide(db: Session, approval_id: int, admin: User, approve: bool, reason: str | None) -> ApprovalOut:
    if db.get(Approval, approval_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Approval not found")
    try:
        approval = service.decide_approval(db, approval_id, admin, approve, reason)
    except service.Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    logger.info("Approval %s %s by user id=%s", approval.id, approval.status, admin.id)
    return _approval_out(db, approval)


@router.post("/workflow/approvals/{approval_id}/approve", response_model=ApprovalOut)
def approve(approval_id: int, payload: ApprovalDecision, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    return _decide(db, approval_id, user, True, payload.reason)


@router.post("/workflow/approvals/{approval_id}/reject", response_model=ApprovalOut)
def reject(approval_id: int, payload: RejectDecision, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    return _decide(db, approval_id, user, False, payload.reason)
