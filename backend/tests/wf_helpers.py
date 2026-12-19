"""Shared helpers for the Phase 7 workflow tests."""
from app.models import Ticket, User

TITLE = "Printer shows offline on floor two"
DESC = "The office printer says offline since this morning and nothing prints."


def make_ticket(client, headers, title=TITLE, description=DESC, category="Other"):
    r = client.post("/api/tickets", headers=headers, json={"title": title, "description": description, "category": category})
    assert r.status_code == 201, r.text
    return r.json()


def uid(db, email: str) -> int:
    return db.query(User).filter(User.email == email).one().id


def fresh(db, ticket_id: int) -> Ticket:
    db.expire_all()
    return db.get(Ticket, ticket_id)


def add_rule(client, headers, kind, name, conditions=None, action=None, position=100, expect=201):
    r = client.post("/api/automation/rules", headers=headers, json={
        "kind": kind, "name": name, "conditions": conditions or {}, "action": action or {}, "position": position})
    assert r.status_code == expect, r.text
    return r.json()
