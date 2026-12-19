"""Create demo users (and optionally sample tickets) for local development.

Run from the backend folder:
    python -m app.seed                  # users only
    python -m app.seed --demo-tickets   # users + sample tickets

Safe to run repeatedly: existing users are skipped. Refuses to run outside development.
"""
import argparse
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.enums import Category, Priority, Role, Status
from app.models import Ticket, User
from app.security import hash_password
from app.services.events import log_event

logger = logging.getLogger("servicedesk.seed")

DEMO_USERS = [
    ("admin@example.com", "Asha Admin", "IT Administration", Role.admin),
    ("agent1@example.com", "Ravi Agent", "IT Support", Role.agent),
    ("agent2@example.com", "Meera Agent", "IT Support", Role.agent),
    ("employee1@example.com", "Priya Employee", "Finance", Role.employee),
    ("employee2@example.com", "Karan Employee", "Sales", Role.employee),
]

# (requester, title, description, category, priority, status, assignee)
DEMO_TICKETS = [
    ("employee1@example.com", "VPN drops every few minutes",
     "My VPN disconnects every 5-10 minutes when working from home.", Category.network, Priority.high, Status.open, None),
    ("employee1@example.com", "Cannot log in to Outlook",
     "Outlook keeps asking for my password after the reset.", Category.email, Priority.medium, Status.in_progress, "agent1@example.com"),
    ("employee2@example.com", "Laptop will not charge",
     "Charger light is on but battery stays at 0%.", Category.hardware, Priority.medium, Status.waiting, "agent2@example.com"),
    ("employee2@example.com", "Production server unreachable",
     "The whole Sales team cannot reach the CRM server.", Category.network, Priority.critical, Status.in_progress, "agent1@example.com"),
    ("employee1@example.com", "Need Adobe Reader installed",
     "Please install Adobe Reader on my workstation.", Category.software, Priority.low, Status.resolved, "agent2@example.com"),
    ("employee2@example.com", "Account locked after password reset",
     "My account shows locked out and I cannot sign in anywhere.", Category.account_access, Priority.high, Status.open, None),
]


def seed(db: Session, password: str, demo_tickets: bool = False) -> dict:
    created_users = 0
    for email, name, dept, role in DEMO_USERS:
        if not db.scalar(select(User).where(User.email == email)):
            db.add(User(email=email, full_name=name, department=dept,
                        password_hash=hash_password(password), role=role.value))
            created_users += 1
    db.commit()

    created_tickets = 0
    if demo_tickets and not db.scalar(select(func.count()).select_from(Ticket)):
        by_email = {u.email: u for u in db.scalars(select(User)).all()}
        now = datetime.now(timezone.utc)
        for index, (requester, title, desc, cat, prio, status, assignee) in enumerate(DEMO_TICKETS):
            # Spread creation times over the last couple of days so dashboards look realistic.
            created = now - timedelta(hours=(len(DEMO_TICKETS) - index) * 7)
            resolved = created + timedelta(hours=5) if status in (Status.resolved, Status.closed) else None
            ticket = Ticket(
                requester_id=by_email[requester].id, title=title, description=desc,
                category=cat.value, priority=prio.value, status=status.value,
                assignee_id=by_email[assignee].id if assignee else None,
                created_at=created, updated_at=resolved or created, resolved_at=resolved,
            )
            db.add(ticket)
            db.flush()
            ticket.ticket_number = f"TKT-{ticket.id:04d}"
            log_event(db, ticket.id, "ticket_created", detail="Demo data", outcome="Ticket opened")
            created_tickets += 1
        db.commit()
    return {"users": created_users, "tickets": created_tickets}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Seed demo data")
    parser.add_argument("--demo-tickets", action="store_true", help="also create sample tickets")
    args = parser.parse_args()

    settings = get_settings()
    if settings.environment != "development":
        raise SystemExit("Refusing to seed: ENVIRONMENT is not 'development'.")
    if not settings.seed_password:
        raise SystemExit("Set SEED_PASSWORD in backend/.env first (see .env.example).")

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        result = seed(db, settings.seed_password, args.demo_tickets)
    logger.info("Seed complete: %s new users, %s new tickets", result["users"], result["tickets"])


if __name__ == "__main__":
    main()
