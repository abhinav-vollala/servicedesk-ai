def create(client, headers, title="VPN keeps dropping", description="It disconnects every few minutes", **extra):
    response = client.post(
        "/api/tickets", headers=headers, json={"title": title, "description": description, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def agent_id(client, people, name):
    me = client.get("/api/auth/me", headers=people[name])
    return me.json()["id"]


# ---------- creation ----------
def test_create_ticket_defaults(client, people):
    ticket = create(client, people["emp1"], category="Network")
    assert ticket["ticket_number"] == f"TKT-{ticket['id']:04d}"
    assert ticket["status"] == "open"
    assert ticket["priority"] == "Medium"
    assert ticket["category"] == "Network"
    assert ticket["assignee"] is None
    assert ticket["created_at"].endswith(("Z", "+00:00"))  # timezone-aware


def test_create_ticket_validation(client, people):
    bad_title = client.post("/api/tickets", headers=people["emp1"], json={"title": "x", "description": "long enough"})
    bad_category = client.post(
        "/api/tickets", headers=people["emp1"],
        json={"title": "Title", "description": "long enough", "category": "Cooking"},
    )
    assert bad_title.status_code == 422
    assert bad_category.status_code == 422


def test_create_requires_login(client):
    assert client.post("/api/tickets", json={"title": "abc", "description": "long enough"}).status_code == 401


def test_employee_cannot_set_priority_on_create(client, people):
    ticket = create(client, people["emp1"], priority="Critical")  # extra field is ignored
    assert ticket["priority"] == "Medium"


# ---------- visibility (RBAC) ----------
def test_employee_sees_only_own_tickets(client, people):
    mine = create(client, people["emp1"])
    theirs = create(client, people["emp2"])
    listing = client.get("/api/tickets", headers=people["emp1"]).json()
    assert [t["id"] for t in listing["items"]] == [mine["id"]]
    assert client.get(f"/api/tickets/{theirs['id']}", headers=people["emp1"]).status_code == 404


def test_agent_sees_unassigned_and_own_but_not_others(client, people):
    ticket = create(client, people["emp1"])
    tid = ticket["id"]
    # Unassigned: visible to both agents.
    assert client.get(f"/api/tickets/{tid}", headers=people["agent1"]).status_code == 200
    assert client.get(f"/api/tickets/{tid}", headers=people["agent2"]).status_code == 200
    # Agent 1 claims it.
    claim = client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"assignee_id": agent_id(client, people, "agent1")})
    assert claim.status_code == 200
    # Now invisible to agent 2, still visible to agent 1 and the admin.
    assert client.get(f"/api/tickets/{tid}", headers=people["agent2"]).status_code == 404
    assert client.get(f"/api/tickets/{tid}", headers=people["agent1"]).status_code == 200
    assert client.get(f"/api/tickets/{tid}", headers=people["admin"]).status_code == 200
    assert client.get("/api/tickets", headers=people["agent2"]).json()["total"] == 0


def test_admin_sees_everything(client, people):
    create(client, people["emp1"])
    create(client, people["emp2"])
    assert client.get("/api/tickets", headers=people["admin"]).json()["total"] == 2


# ---------- updates ----------
def test_employee_cannot_update_ticket(client, people):
    tid = create(client, people["emp1"])["id"]
    assert client.patch(f"/api/tickets/{tid}", headers=people["emp1"], json={"status": "closed"}).status_code == 403


def test_agent_updates_status_and_resolved_at(client, people):
    tid = create(client, people["emp1"])["id"]
    resolved = client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "resolved"}).json()
    assert resolved["status"] == "resolved" and resolved["resolved_at"] is not None
    reopened = client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "open"}).json()
    assert reopened["resolved_at"] is None


def test_agent_can_change_priority_and_category(client, people):
    tid = create(client, people["emp1"])["id"]
    updated = client.patch(
        f"/api/tickets/{tid}", headers=people["agent1"], json={"priority": "High", "category": "Hardware"}
    ).json()
    assert updated["priority"] == "High" and updated["category"] == "Hardware"


def test_invalid_status_rejected(client, people):
    tid = create(client, people["emp1"])["id"]
    assert client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "banana"}).status_code == 422


def test_assignment_rules(client, people):
    tid = create(client, people["emp1"])["id"]
    a2 = agent_id(client, people, "agent2")
    # An agent may not hand a ticket to a colleague; only admins can.
    assert client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"assignee_id": a2}).status_code == 403
    assert client.patch(f"/api/tickets/{tid}", headers=people["admin"], json={"assignee_id": a2}).status_code == 200
    # Assignee must be an agent, not an employee or a missing user.
    emp_id = client.get("/api/auth/me", headers=people["emp1"]).json()["id"]
    assert client.patch(f"/api/tickets/{tid}", headers=people["admin"], json={"assignee_id": emp_id}).status_code == 400
    assert client.patch(f"/api/tickets/{tid}", headers=people["admin"], json={"assignee_id": 9999}).status_code == 400
    # Unassign.
    cleared = client.patch(f"/api/tickets/{tid}", headers=people["admin"], json={"assignee_id": None}).json()
    assert cleared["assignee"] is None


# ---------- escalation ----------
def test_escalate_bumps_priority_once(client, people):
    tid = create(client, people["emp1"])["id"]
    first = client.post(f"/api/tickets/{tid}/escalate", headers=people["agent1"], json={"reason": "Out of my depth"})
    assert first.status_code == 200
    assert first.json()["escalated"] is True and first.json()["priority"] == "High"
    assert client.post(f"/api/tickets/{tid}/escalate", headers=people["agent1"], json={"reason": "Again"}).status_code == 409


def test_escalate_caps_at_critical_and_is_staff_only(client, people):
    tid = create(client, people["emp1"])["id"]
    client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"priority": "Critical"})
    result = client.post(f"/api/tickets/{tid}/escalate", headers=people["agent1"], json={"reason": "Outage"}).json()
    assert result["priority"] == "Critical"
    other = create(client, people["emp1"])["id"]
    assert client.post(f"/api/tickets/{other}/escalate", headers=people["emp1"], json={"reason": "pls"}).status_code == 403


# ---------- comments ----------
def test_internal_comments_hidden_from_employee(client, people):
    tid = create(client, people["emp1"])["id"]
    client.post(f"/api/tickets/{tid}/comments", headers=people["agent1"], json={"body": "Public reply"})
    client.post(f"/api/tickets/{tid}/comments", headers=people["agent1"], json={"body": "Secret note", "is_internal": True})
    employee_view = client.get(f"/api/tickets/{tid}", headers=people["emp1"]).json()["comments"]
    agent_view = client.get(f"/api/tickets/{tid}", headers=people["agent1"]).json()["comments"]
    assert [c["body"] for c in employee_view] == ["Public reply"]
    assert [c["body"] for c in agent_view] == ["Public reply", "Secret note"]


def test_employee_cannot_write_internal_comment(client, people):
    tid = create(client, people["emp1"])["id"]
    response = client.post(f"/api/tickets/{tid}/comments", headers=people["emp1"], json={"body": "hi", "is_internal": True})
    assert response.status_code == 201
    assert response.json()["is_internal"] is False


def test_cannot_comment_on_someone_elses_ticket(client, people):
    tid = create(client, people["emp1"])["id"]
    assert client.post(f"/api/tickets/{tid}/comments", headers=people["emp2"], json={"body": "hi"}).status_code == 404


# ---------- listing: filters, search, paging ----------
def test_filters_search_and_paging(client, people):
    create(client, people["emp1"], title="VPN broken", description="cannot connect", category="Network")
    create(client, people["emp1"], title="Printer jam", description="paper stuck", category="Hardware")
    create(client, people["emp1"], title="Outlook crash", description="mail app closes", category="Email")
    admin = people["admin"]
    assert client.get("/api/tickets?category=Hardware", headers=admin).json()["total"] == 1
    assert client.get("/api/tickets?q=vpn", headers=admin).json()["total"] == 1
    assert client.get("/api/tickets?q=PAPER", headers=admin).json()["total"] == 1  # case-insensitive
    assert client.get("/api/tickets?q=%25", headers=admin).json()["total"] == 0  # "%" is not a wildcard
    page = client.get("/api/tickets?limit=2&offset=0", headers=admin).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert client.get("/api/tickets?status=closed", headers=admin).json()["total"] == 0
    assert client.get("/api/tickets?limit=0", headers=admin).status_code == 422


def test_newest_first(client, people):
    first = create(client, people["emp1"], title="First one")
    second = create(client, people["emp1"], title="Second one")
    ids = [t["id"] for t in client.get("/api/tickets", headers=people["admin"]).json()["items"]]
    assert ids == [second["id"], first["id"]]


# ---------- audit trail ----------
def test_actions_write_workflow_events(client, people, db):
    from app.models import WorkflowEvent

    tid = create(client, people["emp1"])["id"]
    client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "in_progress"})
    client.post(f"/api/tickets/{tid}/escalate", headers=people["agent1"], json={"reason": "Needs network team"})
    # Phase 7: the automatic intake workflow adds its own step events (they carry a run_id); the audit
    # trail of the human actions is the events WITHOUT a run id.
    steps = [e.step for e in db.query(WorkflowEvent).filter_by(ticket_id=tid, run_id=None).order_by(WorkflowEvent.id)]
    assert steps == ["ticket_created", "status_changed", "escalated"]


# ---------- dashboard stats ----------
def test_stats_are_scoped_and_zero_filled(client, people):
    create(client, people["emp1"], category="Network")
    t2 = create(client, people["emp1"], category="Email")["id"]
    create(client, people["emp2"], category="Network")
    client.patch(f"/api/tickets/{t2}", headers=people["agent1"], json={"status": "resolved", "priority": "High"})

    admin = client.get("/api/tickets/stats", headers=people["admin"]).json()
    assert admin["total"] == 3 and admin["open"] == 2 and admin["resolved"] == 1
    assert admin["by_category"]["Network"] == 2 and admin["by_category"]["Hardware"] == 0
    assert set(admin["by_status"]) == {"open", "in_progress", "waiting", "resolved", "closed"}
    assert admin["avg_resolution_hours"] is not None and admin["avg_resolution_hours"] >= 0
    assert admin["unassigned"] == 2  # the resolved one is not counted as needing work

    emp = client.get("/api/tickets/stats", headers=people["emp1"]).json()
    assert emp["total"] == 2  # employee1's own tickets only, never employee2's


def test_stats_urgent_counts_only_open_high_or_critical(client, people):
    a = create(client, people["emp1"])["id"]
    b = create(client, people["emp1"])["id"]
    client.patch(f"/api/tickets/{a}", headers=people["agent1"], json={"priority": "Critical"})
    client.patch(f"/api/tickets/{b}", headers=people["agent1"], json={"priority": "High", "status": "closed"})
    stats = client.get("/api/tickets/stats", headers=people["admin"]).json()
    assert stats["critical_or_high_open"] == 1


def test_stats_requires_login(client):
    assert client.get("/api/tickets/stats").status_code == 401
