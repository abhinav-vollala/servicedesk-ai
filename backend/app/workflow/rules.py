"""Automation rules: validated data, never code.

A rule has CONDITIONS (all given lists must match; any item inside a list may match; an empty set of
conditions matches every ticket) and an ACTION. Rules only ever read what the requester wrote (title and
description), never comments or internal notes.
"""
import json
import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import Category, Priority, Role
from app.models import AutomationRule, Ticket, User
from app.workflow.sla import TERMINAL

KINDS = ("routing", "priority")


class Conditions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categories: list[Category] = Field(default_factory=list, max_length=6)
    priorities: list[Priority] = Field(default_factory=list, max_length=4)
    keywords: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, values: list[str]) -> list[str]:
        out = []
        for value in values:
            value = " ".join(value.split())
            if not 2 <= len(value) <= 40:
                raise ValueError("Each keyword must be 2-40 characters")
            out.append(value)
        return out


class RoutingAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assign: str = Field(pattern="^(least_loaded|agent)$")
    agent_id: int | None = None                                  # for assign == "agent"
    agent_ids: list[int] = Field(default_factory=list, max_length=50)  # optional pool for "least_loaded"

    @model_validator(mode="after")
    def check(self):
        if self.assign == "agent" and self.agent_id is None:
            raise ValueError("agent_id is required when assign is 'agent'")
        if self.assign == "least_loaded" and self.agent_id is not None:
            raise ValueError("agent_id is only for assign 'agent'; use agent_ids for a pool")
        return self


class PriorityAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_priority: Priority


def parse_action(kind: str, raw: dict) -> BaseModel:
    if kind == "routing":
        return RoutingAction.model_validate(raw)
    if kind == "priority":
        return PriorityAction.model_validate(raw)
    raise ValueError(f"Unknown rule kind {kind!r}")


def requester_text(ticket: Ticket) -> str:
    return f"{ticket.title}\n{ticket.description}"


def phrase_in(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(phrase)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None


def matches(conditions: Conditions, ticket: Ticket) -> tuple[bool, list[str]]:
    """(matched?, the evidence). Evidence is recorded in the workflow history for staff."""
    evidence: list[str] = []
    if conditions.categories:
        if ticket.category not in [c.value for c in conditions.categories]:
            return False, []
        evidence.append(f"category {ticket.category}")
    if conditions.priorities:
        if ticket.priority not in [p.value for p in conditions.priorities]:
            return False, []
        evidence.append(f"priority {ticket.priority}")
    if conditions.keywords:
        text = requester_text(ticket)
        hit = [k for k in conditions.keywords if phrase_in(text, k)]
        if not hit:
            return False, []
        evidence.append("keywords " + ", ".join(f'"{k}"' for k in hit))
    return True, evidence


@dataclass
class LoadedRule:
    row: AutomationRule
    conditions: Conditions
    action: BaseModel


def load_rules(db: Session, kind: str) -> list[LoadedRule]:
    """Enabled rules in a deterministic order. A rule that no longer validates is skipped, never fatal."""
    rows = db.scalars(
        select(AutomationRule).where(AutomationRule.kind == kind, AutomationRule.enabled.is_(True))
        .order_by(AutomationRule.position, AutomationRule.id)
    )
    loaded = []
    for row in rows:
        try:
            loaded.append(LoadedRule(row, Conditions.model_validate(json.loads(row.conditions_json)),
                                     parse_action(kind, json.loads(row.action_json))))
        except Exception:  # noqa: BLE001 - corrupt rule data must not break ticket handling
            continue
    return loaded


def first_priority_rule(db: Session, ticket: Ticket) -> tuple[Priority, LoadedRule, list[str]] | None:
    for rule in load_rules(db, "priority"):
        ok, evidence = matches(rule.conditions, ticket)
        if ok:
            return rule.action.set_priority, rule, evidence
    return None


def agent_loads(db: Session, candidate_ids: list[int] | None = None) -> list[tuple[int, int]]:
    """[(open_ticket_count, agent_id)] for every ACTIVE agent (optionally restricted), sorted deterministically:
    fewest open tickets first, then LOWEST agent id. The same inputs always give the same agent."""
    agents = select(User.id).where(User.role == Role.agent.value, User.is_active.is_(True))
    if candidate_ids:
        agents = agents.where(User.id.in_(candidate_ids))
    ids = list(db.scalars(agents))
    if not ids:
        return []
    counts = dict(db.execute(
        select(Ticket.assignee_id, func.count()).where(Ticket.assignee_id.in_(ids), Ticket.status.not_in(TERMINAL))
        .group_by(Ticket.assignee_id)
    ).all())
    return sorted((counts.get(i, 0), i) for i in ids)


def satisfies(db: Session, agent_id: int | None, rule: "LoadedRule") -> bool:
    """Is `agent_id` already a valid answer for this rule? A least-loaded rule is satisfied by ANY active agent in its
    pool: moving a ticket just because another agent is momentarily lighter would churn assignments and approvals."""
    agent = db.get(User, agent_id) if agent_id else None
    if not agent or not agent.is_active or agent.role != Role.agent.value:
        return False
    action: RoutingAction = rule.action  # type: ignore[assignment]
    if action.assign == "agent":
        return agent.id == action.agent_id
    return not action.agent_ids or agent.id in action.agent_ids


def first_routing_target(db: Session, ticket: Ticket) -> tuple[User, LoadedRule, list[str]] | None:
    """The first matching rule whose target is a usable (active) agent."""
    for rule in load_rules(db, "routing"):
        ok, evidence = matches(rule.conditions, ticket)
        if not ok:
            continue
        action: RoutingAction = rule.action  # type: ignore[assignment]
        if action.assign == "agent":
            agent = db.get(User, action.agent_id)
            if agent and agent.is_active and agent.role == Role.agent.value:
                return agent, rule, evidence
            continue  # that rule's agent is gone or inactive: try the next rule
        loads = agent_loads(db, action.agent_ids or None)
        if loads:
            count, agent_id = loads[0]
            evidence = evidence + [f"least loaded ({count} open)"]
            return db.get(User, agent_id), rule, evidence
    return None


STARTER_RULES = [
    ("priority", "Security wording is Critical", 10,
     {"keywords": ["ransomware", "data breach", "security incident", "malware"]}, {"set_priority": "Critical"}),
    ("routing", "Everything else goes to the least-loaded agent", 1000, {}, {"assign": "least_loaded"}),
]
