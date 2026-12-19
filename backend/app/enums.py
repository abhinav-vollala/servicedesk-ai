"""Allowed values for role / category / priority / status.

StrEnum members behave like plain strings (Role.admin == "admin"), so they work
in comparisons, JSON, and database columns without conversion.
"""
from enum import StrEnum


class Role(StrEnum):
    employee = "employee"
    agent = "agent"
    admin = "admin"


class Category(StrEnum):
    network = "Network"
    hardware = "Hardware"
    software = "Software"
    account_access = "Account and Access"
    email = "Email"
    other = "Other"


class Priority(StrEnum):
    low = "Low"
    medium = "Medium"
    high = "High"
    critical = "Critical"


# Lowest to highest. Used when escalation bumps a ticket up one level.
PRIORITY_ORDER = [Priority.low, Priority.medium, Priority.high, Priority.critical]


class Status(StrEnum):
    open = "open"
    in_progress = "in_progress"
    waiting = "waiting"
    resolved = "resolved"
    closed = "closed"


class SuggestionStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    edited = "edited"
    rejected = "rejected"
    superseded = "superseded"  # replaced by a regenerated draft before anyone reviewed it


class FieldSource(StrEnum):
    """Who last set a ticket field. Automation may only write fields that are not `human`."""
    default = "default"        # the system default, nobody chose it
    human = "human"            # a person chose it (employee, agent or admin)
    automation = "automation"  # a workflow rule or the classifier chose it


class RunStatus(StrEnum):
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    awaiting_approval = "awaiting_approval"
    cancelled = "cancelled"


class ApprovalStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    expired = "expired"


class ApprovalAction(StrEnum):
    escalate_critical = "escalate_critical"  # raising a ticket to Critical after an SLA breach
    reassign = "reassign"                    # changing the agent of an already-assigned ticket
