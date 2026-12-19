from sqlalchemy import func, select

from app.models import Ticket, User
from app.seed import DEMO_USERS, seed
from app.security import verify_password


def test_seed_creates_users_once(db):
    first = seed(db, "Seed-Test-Pw1")
    second = seed(db, "Seed-Test-Pw1")
    assert first["users"] == len(DEMO_USERS)
    assert second["users"] == 0
    assert db.scalar(select(func.count()).select_from(User)) == len(DEMO_USERS)


def test_seed_hashes_passwords_and_covers_all_roles(db):
    seed(db, "Seed-Test-Pw1")
    users = db.scalars(select(User)).all()
    assert {u.role for u in users} == {"admin", "agent", "employee"}
    assert all(u.password_hash != "Seed-Test-Pw1" for u in users)
    assert all(verify_password("Seed-Test-Pw1", u.password_hash) for u in users)


def test_seed_demo_tickets_only_once(db):
    assert seed(db, "Seed-Test-Pw1", demo_tickets=True)["tickets"] == 6
    assert seed(db, "Seed-Test-Pw1", demo_tickets=True)["tickets"] == 0
    numbers = db.scalars(select(Ticket.ticket_number)).all()
    assert len(set(numbers)) == 6 and all(n.startswith("TKT-") for n in numbers)


def test_seeded_resolved_ticket_has_resolution_time(db):
    seed(db, "Seed-Test-Pw1", demo_tickets=True)
    resolved = db.scalars(select(Ticket).where(Ticket.status == "resolved")).all()
    assert resolved and all(t.resolved_at and t.resolved_at > t.created_at for t in resolved)
