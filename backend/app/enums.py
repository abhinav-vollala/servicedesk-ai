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
