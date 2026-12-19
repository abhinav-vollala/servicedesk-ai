"""Notifications are private and carry no internal information."""
from datetime import timedelta

from app.models import Notification
from app.workflow import service
from tests.wf_helpers import add_rule, fresh, make_ticket, uid

SECRET_DESC = "SECRETDESCRIPTION the whole story of my private problem with the printer"


def mine(client, headers, **params):
    r = client.get("/api/notifications", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_each_user_sees_only_their_own_notifications(client, people, db):
    add_rule(client, people["admin"], "routing", "pool", {}, {"assign": "least_loaded"})
    t = make_ticket(client, people["emp1"])
    emp1, agent1, agent2, emp2 = (mine(client, people[w]) for w in ("emp1", "agent1", "agent2", "emp2"))
    assert [n["kind"] for n in emp1["items"]] == ["ticket_received"] and emp1["unread"] == 1
    assert [n["kind"] for n in agent1["items"]] == ["ticket_assigned"]
    assert agent2["items"] == [] and emp2["items"] == []
    assert all(n["ticket_id"] == t["id"] for n in emp1["items"] + agent1["items"])


def test_notification_text_never_contains_internal_information(client, people, db):
    add_rule(client, people["admin"], "routing", "RULENAMEXYZ secret routing rule", {}, {"assign": "least_loaded"})
    t = make_ticket(client, people["emp1"], "Printer offline", SECRET_DESC)
    client.post(f"/api/tickets/{t['id']}/comments", headers=people["agent1"], json={"body": "INTERNALNOTE vip customer", "is_internal": True})
    client.post(f"/api/tickets/{t['id']}/escalate", headers=people["agent1"], json={"reason": "ESCALATIONREASON do not share"})
    service.run_tick(db, now=fresh(db, t["id"]).sla_due_at + timedelta(minutes=1))
    everything = " ".join(n.message for n in db.query(Notification))
    for secret in ("SECRETDESCRIPTION", "RULENAMEXYZ", "INTERNALNOTE", "ESCALATIONREASON"):
        assert secret not in everything, secret
    assert db.query(Notification).count() >= 3


def test_employees_never_receive_sla_or_escalation_notices(client, people, db):
    t = make_ticket(client, people["emp1"])
    service.run_tick(db, now=fresh(db, t["id"]).created_at + timedelta(hours=20))               # warning
    service.run_tick(db, now=fresh(db, t["id"]).sla_due_at + timedelta(minutes=1))              # breach
    assert {n["kind"] for n in mine(client, people["emp1"])["items"]} == {"ticket_received"}
    assert {"sla_warning", "sla_breach"} <= {n.kind for n in db.query(Notification)}


def test_marking_read_and_read_all_only_touch_your_own(client, people, db):
    add_rule(client, people["admin"], "routing", "pool", {}, {"assign": "least_loaded"})
    make_ticket(client, people["emp1"])
    make_ticket(client, people["emp2"])
    one = mine(client, people["emp1"])["items"][0]
    assert client.post(f"/api/notifications/{one['id']}/read", headers=people["emp2"]).status_code == 404  # not yours
    assert client.post(f"/api/notifications/{one['id']}/read", headers=people["agent1"]).status_code == 404
    assert mine(client, people["emp1"])["unread"] == 1
    assert client.post(f"/api/notifications/{one['id']}/read", headers=people["emp1"]).json()["read"] is True
    assert mine(client, people["emp1"])["unread"] == 0
    before = mine(client, people["emp2"])["unread"]
    assert client.post("/api/notifications/read-all", headers=people["emp1"]).status_code == 204
    assert mine(client, people["emp2"])["unread"] == before == 1          # emp2 untouched
    assert client.post("/api/notifications/read-all", headers=people["emp2"]).status_code == 204
    assert mine(client, people["emp2"], unread_only=True)["items"] == []


def test_repeating_a_workflow_does_not_duplicate_notifications(client, people, db):
    add_rule(client, people["admin"], "routing", "pool", {}, {"assign": "least_loaded"})
    t = make_ticket(client, people["emp1"])
    before = db.query(Notification).count()
    for _ in range(3):
        client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["admin"])
    assert db.query(Notification).count() == before


def test_notifications_require_login(client):
    assert client.get("/api/notifications").status_code == 401
    assert client.post("/api/notifications/read-all").status_code == 401
