"""The workflows: fixed, named lists of steps. Rules are data; this code is not user-editable.

Protection of human decisions: every step that would change category, priority or assignee first checks the
matching `*_source` column and does nothing if a person set it. The only way automation changes an
already-assigned ticket, or raises a ticket to Critical, is through an ADMIN-approved `Approval`.
"""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.assist import suggest_triage
from app.enums import PRIORITY_ORDER, ApprovalAction, ApprovalStatus, FieldSource, Priority, Role
from app.models import Approval, User
from app.workflow import sla
from app.workflow.engine import AwaitApproval, Step, StepCtx, StepResult
from app.workflow.notify import active_admin_ids, notify
from app.workflow.rules import first_priority_rule, first_routing_target, satisfies

HUMAN = FieldSource.human.value
AUTOMATION = FieldSource.automation.value


def _name(db: Session, user_id: int | None) -> str:
    user = db.get(User, user_id) if user_id else None
    return user.full_name if user else "nobody"


def _level(ctx: StepCtx) -> int:
    return int(ctx.run.idempotency_key.rsplit(":", 1)[1])


def _existing_approval(db: Session, ctx: StepCtx, action: str) -> Approval | None:
    return db.scalar(select(Approval).where(Approval.run_id == ctx.run.run_id, Approval.action == action))


def _gated(db: Session, ctx: StepCtx, action: str, payload: dict, summary: str, apply) -> StepResult:
    """Run `apply(db, ctx, payload)` only after an admin approved; otherwise pause, or stop if refused."""
    approval = _existing_approval(db, ctx, action)
    if approval is None or approval.status == ApprovalStatus.pending.value:
        raise AwaitApproval(action, payload, summary)
    if approval.status == ApprovalStatus.approved.value:
        result = apply(db, ctx, json.loads(approval.payload_json))
        approval.result = (result.outcome or "")[:300]
        return result
    return StepResult("skipped", f"Not applied: the approval was {approval.status}", halt=True)


# ------------------------------------------------------------------ intake
def step_classify(db: Session, ctx: StepCtx) -> StepResult:
    t = ctx.ticket
    if t.category_source == HUMAN:
        return StepResult("skipped", f"Category {t.category} was chosen by a person; not changed")
    triage = suggest_triage(t)
    if not triage.category_confident:
        return StepResult("skipped", f"No confident category suggestion; stays {t.category}", triage.category_explanation)
    if triage.category.value == t.category:
        return StepResult("success", f"Category {t.category} confirmed", triage.category_explanation)
    old, t.category, t.category_source = t.category, triage.category.value, AUTOMATION
    return StepResult("success", f"Category {old} -> {t.category}", triage.category_explanation)


def step_prioritise(db: Session, ctx: StepCtx) -> StepResult:
    t = ctx.ticket
    if t.priority_source == HUMAN:
        return StepResult("skipped", f"Priority {t.priority} was set by a person; not changed")
    new: Priority | None = None
    detail = ""
    hit = first_priority_rule(db, t)
    if hit:
        new, rule, evidence = hit
        detail = f"Rule #{rule.row.id} '{rule.row.name}' matched ({'; '.join(evidence) or 'any ticket'})"
    else:
        triage = suggest_triage(t)
        if triage.priority_confident:
            new, detail = Priority(triage.priority), triage.priority_explanation
    if new is None:
        return StepResult("skipped", f"No priority rule or urgency wording matched; stays {t.priority}")
    if new.value == t.priority:
        return StepResult("success", f"Priority {t.priority} confirmed", detail)
    old, t.priority, t.priority_source = t.priority, new.value, AUTOMATION
    sla.on_priority_change(db, t)
    # Setting the INITIAL priority is prioritisation, not escalation, so it does not need approval.
    return StepResult("success", f"Priority {old} -> {t.priority}", detail)


def step_set_sla(db: Session, ctx: StepCtx) -> StepResult:
    t = ctx.ticket
    sla.start_tracking(db, t, ctx.now)
    hours = sla.hours_for(db, t.priority)
    return StepResult("success", f"SLA: {hours}h for {t.priority} priority, due {t.sla_due_at.isoformat(timespec='minutes')}")


def _apply_reassign(db: Session, ctx: StepCtx, payload: dict) -> StepResult:
    t = ctx.ticket
    target = db.get(User, payload["to_agent"])
    if t.assignee_source == HUMAN or t.assignee_id != payload["from_agent"]:
        return StepResult("skipped", "Not applied: the assignment changed since the approval was requested", halt=True)
    if not target or not target.is_active or target.role != Role.agent.value:
        return StepResult("skipped", "Not applied: the target agent is no longer available", halt=True)
    old = t.assignee_id
    t.assignee_id, t.assignee_source = target.id, AUTOMATION
    return StepResult("success", f"Reassigned from {_name(db, old)} to {target.full_name} (admin approved)")


def step_route(db: Session, ctx: StepCtx) -> StepResult:
    t = ctx.ticket
    # A decided approval wins over re-evaluating the rules: what the admin approved is what gets applied
    # (or refused as stale), even if the rules or loads have shifted since.
    prior = _existing_approval(db, ctx, ApprovalAction.reassign.value)
    if prior is not None:
        return _gated(db, ctx, ApprovalAction.reassign.value, {}, prior.summary, _apply_reassign)
    if t.assignee_source == HUMAN:
        return StepResult("skipped", "Assigned (or deliberately left unassigned) by a person; not changed")
    hit = first_routing_target(db, t)
    if t.assignee_id is None:
        if hit is None:
            return StepResult("skipped", "No routing rule matched; left unassigned")
        agent, rule, evidence = hit
        t.assignee_id, t.assignee_source = agent.id, AUTOMATION
        return StepResult("success", f"Assigned to {agent.full_name}",
                          f"Rule #{rule.row.id} '{rule.row.name}' matched ({'; '.join(evidence) or 'any ticket'})")
    if hit is None or satisfies(db, t.assignee_id, hit[1]):
        return StepResult("skipped", f"Already assigned to {_name(db, t.assignee_id)}; no change needed")
    agent, rule, _evidence = hit
    payload = {"from_agent": t.assignee_id, "to_agent": agent.id}
    summary = f"Reassign {t.ticket_number} from {_name(db, t.assignee_id)} to {agent.full_name} (rule '{rule.row.name}')"
    return _gated(db, ctx, ApprovalAction.reassign.value, payload, summary, _apply_reassign)


def step_notify_intake(db: Session, ctx: StepCtx) -> StepResult:
    t, made = ctx.ticket, 0
    if t.assignee_id:
        made += notify(db, t.assignee_id, t, "ticket_assigned", "New ticket assigned to you:", f"assigned:{t.id}:{t.assignee_id}")
    else:
        for admin_id in active_admin_ids(db):
            made += notify(db, admin_id, t, "ticket_unassigned", "Ticket needs an owner:", f"unassigned:{t.id}:{admin_id}")
    made += notify(db, t.requester_id, t, "ticket_received", "We received your ticket", f"received:{t.id}")
    return StepResult("success", f"{made} notification(s) sent")


# ------------------------------------------------------------------ SLA warning / breach
def step_warn(db: Session, ctx: StepCtx) -> StepResult:
    t = ctx.ticket
    if t.sla_warned_at is not None or t.status in sla.NOT_RUNNING or t.sla_paused_at is not None:
        return StepResult("skipped", "No warning needed", halt=True)
    t.sla_warned_at = ctx.now
    recipients = [t.assignee_id] if t.assignee_id else active_admin_ids(db)
    made = sum(notify(db, uid, t, "sla_warning", "SLA is 75% used for", f"sla-warn:{t.id}:{t.escalation_level or 0}:{uid}") for uid in recipients)
    return StepResult("success", f"SLA warning sent ({made} notification(s))")


def step_evaluate_breach(db: Session, ctx: StepCtx) -> StepResult:
    t, level = ctx.ticket, _level(ctx)
    if (t.escalation_level or 0) >= level:
        return StepResult("skipped", f"Escalation level {level} was already applied", halt=True)
    if t.status in sla.NOT_RUNNING or t.sla_paused_at is not None or t.sla_due_at is None or t.sla_due_at > ctx.now:
        return StepResult("skipped", "The ticket is not overdue any more (resolved, waiting or re-planned)", halt=True)
    if t.sla_breached_at is None:
        t.sla_breached_at = ctx.now
    return StepResult("success", f"SLA breached; escalation level {level}")


def step_notify_breach(db: Session, ctx: StepCtx) -> StepResult:
    t, level = ctx.ticket, _level(ctx)
    recipients = list(dict.fromkeys(([t.assignee_id] if t.assignee_id else []) + active_admin_ids(db)))
    made = sum(notify(db, uid, t, "sla_breach", f"SLA breached (level {level}):", f"sla-breach:{t.id}:{level}:{uid}") for uid in recipients)
    return StepResult("success", f"{made} notification(s) sent")


def _apply_escalation(db: Session, ctx: StepCtx, payload: dict) -> StepResult:
    t, level = ctx.ticket, payload["level"]
    if (t.escalation_level or 0) >= level:
        return StepResult("skipped", f"Escalation level {level} was already applied", halt=True)
    if t.status in sla.NOT_RUNNING:
        return StepResult("skipped", "Not applied: the ticket was resolved or put on hold meanwhile", halt=True)
    target, current = payload["to_priority"], payload["from_priority"]
    if target != current:
        if t.priority != current or t.priority_source == HUMAN:
            return StepResult("skipped", "Not applied: the priority was changed by a person since this was requested", halt=True)
        t.priority, t.priority_source = target, AUTOMATION
    t.escalated = True
    t.escalation_level = level
    sla.restart_window(db, t, ctx.now)  # fresh window at the (possibly new) priority
    note = f"priority {current} -> {target}" if target != current else f"priority stays {t.priority}"
    return StepResult("success", f"Escalated to level {level}: {note}; new SLA due {t.sla_due_at.isoformat(timespec='minutes')}")


def step_escalate(db: Session, ctx: StepCtx) -> StepResult:
    t, level = ctx.ticket, _level(ctx)
    if (t.escalation_level or 0) >= level:
        return StepResult("skipped", f"Escalation level {level} was already applied", halt=True)
    prior = _existing_approval(db, ctx, ApprovalAction.escalate_critical.value)
    if prior is not None:
        return _gated(db, ctx, ApprovalAction.escalate_critical.value, {}, prior.summary, _apply_escalation)
    current = t.priority
    if t.priority_source == HUMAN or current == Priority.critical.value:
        target = current  # never override a person; nothing above Critical
    else:
        target = PRIORITY_ORDER[min(PRIORITY_ORDER.index(Priority(current)) + 1, len(PRIORITY_ORDER) - 1)].value
    payload = {"from_priority": current, "to_priority": target, "level": level}
    if target != current and target == Priority.critical.value:
        summary = f"Raise {t.ticket_number} from {current} to Critical after an SLA breach (escalation level {level})"
        return _gated(db, ctx, ApprovalAction.escalate_critical.value, payload, summary, _apply_escalation)
    return _apply_escalation(db, ctx, payload)


WORKFLOWS: dict[str, list[Step]] = {
    "intake": [
        Step("classify", step_classify), Step("prioritise", step_prioritise), Step("set_sla", step_set_sla),
        Step("route", step_route), Step("notify", step_notify_intake),
    ],
    "sla_warning": [Step("warn", step_warn)],
    "sla_breach": [Step("evaluate", step_evaluate_breach), Step("notify", step_notify_breach), Step("escalate", step_escalate)],
}
