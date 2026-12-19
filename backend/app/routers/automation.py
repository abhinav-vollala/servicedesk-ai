"""Admin configuration of automation: routing/priority rules and SLA hours. Rules are validated data, never code."""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import require_roles
from app.enums import Priority, Role
from app.models import AutomationRule, SlaPolicy, User
from app.schemas import RuleIn, RuleOut, RuleUpdate, SlaPolicyIn, SlaPolicyOut
from app.workflow import sla
from app.workflow.rules import STARTER_RULES, Conditions, parse_action

logger = logging.getLogger("servicedesk.automation")
router = APIRouter(prefix="/api/automation", tags=["automation"])
admin_only = require_roles(Role.admin)


def _out(rule: AutomationRule) -> RuleOut:
    return RuleOut(
        id=rule.id, kind=rule.kind, name=rule.name, enabled=rule.enabled, position=rule.position,
        conditions=json.loads(rule.conditions_json), action=json.loads(rule.action_json),
        created_at=rule.created_at, updated_at=rule.updated_at,
    )


def _check_agents(db: Session, kind: str, action: dict) -> None:
    """Routing targets must be active agents when the rule is saved (and are re-checked every time it runs)."""
    if kind != "routing":
        return
    ids = [action["agent_id"]] if action.get("agent_id") is not None else list(action.get("agent_ids", []))
    for agent_id in ids:
        agent = db.get(User, agent_id)
        if not agent or not agent.is_active or agent.role != Role.agent.value:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"User {agent_id} is not an active agent")


@router.get("/rules", response_model=list[RuleOut])
def list_rules(db: Session = Depends(get_db), user: User = Depends(admin_only)):
    return [_out(r) for r in db.scalars(select(AutomationRule).order_by(AutomationRule.kind, AutomationRule.position, AutomationRule.id))]


@router.post("/rules", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
def create_rule(payload: RuleIn, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    _check_agents(db, payload.kind, payload.action)
    rule = AutomationRule(
        kind=payload.kind, name=payload.name.strip(), enabled=payload.enabled, position=payload.position,
        conditions_json=json.dumps(payload.conditions), action_json=json.dumps(payload.action), created_by=user.id,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    logger.info("Automation rule %s (%s) created by user id=%s", rule.id, rule.kind, user.id)
    return _out(rule)


@router.post("/rules/starter", response_model=list[RuleOut])
def install_starter_rules(db: Session = Depends(get_db), user: User = Depends(admin_only)):
    """Add the two starter rules, only when no rule exists yet (so pressing it twice does nothing)."""
    if db.scalar(select(AutomationRule.id).limit(1)) is None:
        for kind, name, position, conditions, action in STARTER_RULES:
            db.add(AutomationRule(kind=kind, name=name, position=position, conditions_json=json.dumps(Conditions.model_validate(conditions).model_dump(mode="json")),
                                  action_json=json.dumps(parse_action(kind, action).model_dump(mode="json", exclude_none=True)), created_by=user.id))
        db.commit()
    return list_rules(db, user)


@router.patch("/rules/{rule_id}", response_model=RuleOut)
def update_rule(rule_id: int, payload: RuleUpdate, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    rule = db.get(AutomationRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rule not found")
    changes = payload.model_dump(exclude_unset=True)
    try:
        if "conditions" in changes and changes["conditions"] is not None:
            rule.conditions_json = json.dumps(Conditions.model_validate(changes["conditions"]).model_dump(mode="json"))
        if "action" in changes and changes["action"] is not None:
            action = parse_action(rule.kind, changes["action"]).model_dump(mode="json", exclude_none=True)
            _check_agents(db, rule.kind, action)
            rule.action_json = json.dumps(action)
    except ValueError as exc:  # pydantic ValidationError is a ValueError
        raise HTTPException(422, str(exc)) from exc
    for field in ("name", "enabled", "position"):
        if changes.get(field) is not None:
            setattr(rule, field, changes[field].strip() if field == "name" else changes[field])
    db.commit()
    db.refresh(rule)
    return _out(rule)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    rule = db.get(AutomationRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rule not found")
    db.delete(rule)
    db.commit()


@router.get("/sla", response_model=SlaPolicyOut)
def get_sla(db: Session = Depends(get_db), user: User = Depends(admin_only)):
    return SlaPolicyOut(hours=sla.policy_hours(db), defaults=sla.DEFAULT_HOURS, customised=db.scalar(select(SlaPolicy.id).limit(1)) is not None)


@router.put("/sla", response_model=SlaPolicyOut)
def put_sla(payload: SlaPolicyIn, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    """New hours apply to SLA windows computed from now on (new tickets, priority changes, new escalation windows)."""
    existing = {p.priority: p for p in db.scalars(select(SlaPolicy))}
    for priority in Priority:
        hours = payload.hours[priority.value]
        if priority.value in existing:
            existing[priority.value].resolution_hours = hours
        else:
            db.add(SlaPolicy(priority=priority.value, resolution_hours=hours))
    db.commit()
    logger.info("SLA policy updated by user id=%s", user.id)
    return get_sla(db, user)
