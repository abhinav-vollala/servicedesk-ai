"""Who may see and do what in the workflow API, plus ticket SLA visibility."""
from tests.wf_helpers import add_rule, fresh, make_ticket, uid

ADMIN_ONLY = [
    ("get", "/api/workflow/approvals"), ("post", "/api/workflow/sla-check"),
    ("get", "/api/automation/rules"), ("post", "/api/automation/rules/starter"), ("get", "/api/automation/sla"),
]


def test_unauthenticated_requests_are_rejected_everywhere(client, people):
    t = make_ticket(client, people["emp1"])
    for method, path in ADMIN_ONLY + [("get", "/api/workflow/runs"), ("post", f"/api/tickets/{t['id']}/automation/run"), ("get", "/api/notifications")]:
        assert getattr(client, method)(path).status_code == 401, path


def test_employees_get_403_on_all_workflow_and_automation_routes(client, people, db):
    t = make_ticket(client, people["emp1"])  # their OWN ticket: still no access to the internals
    from app.models import WorkflowRun

    run_id = db.query(WorkflowRun).first().run_id
    for method, path in ADMIN_ONLY + [
        ("get", "/api/workflow/runs"), ("get", f"/api/workflow/runs/{run_id}"), ("post", f"/api/workflow/runs/{run_id}/retry"),
        ("post", f"/api/tickets/{t['id']}/automation/run"), ("put", "/api/automation/sla"),
    ]:
        r = getattr(client, method)(path, headers=people["emp1"])
        assert r.status_code in (403, 422), (method, path, r.status_code)
        assert r.status_code == 403 or method == "put"
    assert client.post("/api/automation/rules", headers=people["emp1"], json={"kind": "priority", "name": "x1", "action": {"set_priority": "Low"}}).status_code == 403
    assert client.put("/api/automation/sla", headers=people["emp1"], json={"hours": {"Critical": 1, "High": 2, "Medium": 3, "Low": 4}}).status_code == 403


def test_agents_cannot_use_admin_only_routes(client, people, db):
    t = make_ticket(client, people["emp1"])
    from app.models import WorkflowRun

    run_id = db.query(WorkflowRun).first().run_id
    for method, path in ADMIN_ONLY + [("post", f"/api/workflow/runs/{run_id}/retry")]:
        assert getattr(client, method)(path, headers=people["agent1"]).status_code == 403, path
    assert client.delete("/api/automation/rules/1", headers=people["agent1"]).status_code == 403
    assert client.patch("/api/automation/rules/1", headers=people["agent1"], json={"name": "zz"}).status_code == 403
    assert client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["agent1"]).status_code == 201  # staff may re-run


def test_agents_only_see_runs_of_tickets_they_may_see(client, people, db):
    add_rule(client, people["admin"], "routing", "agent2 gets all", {}, {"assign": "agent", "agent_id": uid(db, "agent2@t.com")})
    t = make_ticket(client, people["emp1"])  # assigned to agent2
    mine = client.get("/api/workflow/runs", headers=people["agent2"]).json()
    theirs = client.get("/api/workflow/runs", headers=people["agent1"]).json()
    assert mine["total"] == 1 and mine["items"][0]["ticket_id"] == t["id"]
    assert theirs["total"] == 0 and theirs["items"] == []
    run_id = mine["items"][0]["run_id"]
    assert client.get(f"/api/workflow/runs/{run_id}", headers=people["agent2"]).status_code == 200
    assert client.get(f"/api/workflow/runs/{run_id}", headers=people["agent1"]).status_code == 404   # exists, but not theirs
    assert client.get("/api/workflow/runs/nonexistent", headers=people["agent1"]).status_code == 404
    assert client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["agent1"]).status_code == 404
    assert client.get(f"/api/workflow/runs?ticket_id={t['id']}", headers=people["agent1"]).json()["total"] == 0
    assert client.get("/api/workflow/runs", headers=people["admin"]).json()["total"] == 1


def test_run_error_text_is_for_admins_only(client, people, db, monkeypatch):
    from app.workflow import steps
    from app.workflow.engine import Step

    def boom(d, c):
        raise RuntimeError("INTERNALDETAIL secret path /srv/x")

    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step("classify", boom)])
    make_ticket(client, people["emp1"])
    admin_view = client.get("/api/workflow/runs", headers=people["admin"]).json()["items"][0]
    agent_view = client.get("/api/workflow/runs", headers=people["agent1"]).json()["items"][0]
    assert admin_view["status"] == "failed" and "INTERNALDETAIL" in admin_view["error"]
    assert agent_view["error"] is None


def test_filters_and_paging_on_the_run_list(client, people, db):
    for _ in range(3):
        make_ticket(client, people["emp1"])
    admin = people["admin"]
    assert client.get("/api/workflow/runs?limit=2", headers=admin).json()["total"] == 3
    assert len(client.get("/api/workflow/runs?limit=2", headers=admin).json()["items"]) == 2
    assert client.get("/api/workflow/runs?workflow=sla_breach", headers=admin).json()["total"] == 0
    assert client.get("/api/workflow/runs?status=succeeded", headers=admin).json()["total"] == 3


# ---------------------------------------------------------------- what employees see on a ticket
def test_ticket_detail_has_sla_for_staff_but_not_for_employees(client, people, db):
    t = make_ticket(client, people["emp1"])
    staff = client.get(f"/api/tickets/{t['id']}", headers=people["agent1"]).json()
    mine = client.get(f"/api/tickets/{t['id']}", headers=people["emp1"]).json()
    assert staff["sla"]["state"] == "on_track" and staff["sla"]["due_at"] and staff["sla"]["escalation_level"] == 0
    assert mine["sla"] is None
    assert "sla_due_at" not in mine and "escalation_level" not in mine


def test_ticket_lists_never_expose_internal_workflow_fields_to_employees(client, people):
    make_ticket(client, people["emp1"])
    item = client.get("/api/tickets", headers=people["emp1"]).json()["items"][0]
    assert not {"sla_due_at", "sla", "category_source", "priority_source", "assignee_source", "escalation_level"} & set(item)


def test_sla_counters_in_stats_are_zero_for_employees(client, people, db):
    from datetime import timedelta

    from app.workflow import service

    t = make_ticket(client, people["emp1"])
    service.run_tick(db, now=fresh(db, t["id"]).sla_due_at + timedelta(minutes=1))
    assert client.get("/api/tickets/stats", headers=people["admin"]).json()["sla_breached"] == 1
    emp = client.get("/api/tickets/stats", headers=people["emp1"]).json()
    assert emp["sla_breached"] == 0 and emp["sla_at_risk"] == 0


def test_manual_escalation_appears_in_the_workflow_history_once(client, people, db):
    t = make_ticket(client, people["emp1"])
    client.patch(f"/api/tickets/{t['id']}", headers=people["agent1"], json={"assignee_id": uid(db, "agent1@t.com")})
    assert client.post(f"/api/tickets/{t['id']}/escalate", headers=people["agent1"], json={"reason": "Needs the network team"}).status_code == 200
    assert client.post(f"/api/tickets/{t['id']}/escalate", headers=people["agent1"], json={"reason": "again please"}).status_code == 409
    runs = client.get(f"/api/workflow/runs?workflow=manual_escalation", headers=people["agent1"]).json()
    assert runs["total"] == 1 and runs["items"][0]["status"] == "succeeded"
    got = fresh(db, t["id"])
    assert got.escalation_level == 1 and got.priority_source == "human"


def test_post_ticket_response_reflects_what_intake_decided(client, people, db):
    add_rule(client, people["admin"], "routing", "pool", {}, {"assign": "least_loaded"})
    r = client.post("/api/tickets", headers=people["emp1"], json={"title": "VPN keeps disconnecting", "description": "My VPN drops every few minutes.", "category": "Other"})
    body = r.json()
    assert r.status_code == 201 and body["category"] == "Network" and body["assignee"]["email"] == "agent1@t.com"
