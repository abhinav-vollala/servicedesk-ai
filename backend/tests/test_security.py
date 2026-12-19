"""Phase 8: cross-cutting security tests.

The per-feature tests already cover each feature's own rules. These tests look at the API as a whole:

* every endpoint has an explicit, tested answer to "who may call this?" (and a new endpoint fails the
  suite until someone decides),
* forged or stale credentials never work,
* clients cannot set fields they do not own (mass assignment),
* one user can never reach another user's data,
* hostile-looking input is treated as data,
* responses do not leak secrets.

Everything uses the in-memory test database.
"""
import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from jose import jwt

from app.config import get_settings
from app.main import app
from app.models import Ticket
from tests.wf_helpers import make_ticket, uid

# ---------------------------------------------------------------------------------------------
# 1. The access matrix. gate: open = no sign-in, any = any signed-in user, staff = agent or admin,
#    admin = admin only. Keep this in step with the routers; the completeness test enforces it.
# ---------------------------------------------------------------------------------------------
MATRIX = {
    ("GET", "/api/health"): "open",
    ("POST", "/api/auth/login"): "open",
    ("POST", "/api/auth/register"): "open",
    ("GET", "/api/auth/me"): "any",
    ("GET", "/api/users"): "admin",
    ("POST", "/api/users"): "admin",
    ("GET", "/api/users/agents"): "staff",
    ("PATCH", "/api/users/{user_id}"): "admin",
    ("POST", "/api/tickets"): "any",
    ("GET", "/api/tickets"): "any",
    ("GET", "/api/tickets/stats"): "any",
    ("GET", "/api/tickets/{ticket_id}"): "any",
    ("PATCH", "/api/tickets/{ticket_id}"): "staff",
    ("POST", "/api/tickets/{ticket_id}/comments"): "any",
    ("POST", "/api/tickets/{ticket_id}/escalate"): "staff",
    ("GET", "/api/tickets/{ticket_id}/assist"): "staff",
    ("POST", "/api/tickets/{ticket_id}/assist/apply-triage"): "staff",
    ("POST", "/api/tickets/{ticket_id}/assist/reply"): "staff",
    ("POST", "/api/tickets/{ticket_id}/suggestions/{suggestion_id}/approve"): "staff",
    ("POST", "/api/tickets/{ticket_id}/suggestions/{suggestion_id}/reject"): "staff",
    ("POST", "/api/tickets/{ticket_id}/automation/run"): "staff",
    ("GET", "/api/kb/status"): "staff",
    ("GET", "/api/kb/documents"): "staff",
    ("POST", "/api/kb/documents"): "admin",
    ("PATCH", "/api/kb/documents/{doc_id}"): "admin",
    ("DELETE", "/api/kb/documents/{doc_id}"): "admin",
    ("GET", "/api/kb/documents/{doc_id}/chunks"): "staff",
    ("POST", "/api/kb/documents/{doc_id}/reindex"): "admin",
    ("POST", "/api/kb/reindex-all"): "admin",
    ("POST", "/api/kb/search"): "staff",
    ("GET", "/api/chat/status"): "any",
    ("POST", "/api/chat/ask"): "any",
    ("GET", "/api/chat/conversations/{conversation_id}"): "any",
    ("POST", "/api/chat/conversations/{conversation_id}/ticket"): "any",
    ("GET", "/api/notifications"): "any",
    ("POST", "/api/notifications/read-all"): "any",
    ("POST", "/api/notifications/{notification_id}/read"): "any",
    ("GET", "/api/workflow/runs"): "staff",
    ("GET", "/api/workflow/runs/{run_id}"): "staff",
    ("POST", "/api/workflow/runs/{run_id}/retry"): "admin",
    ("POST", "/api/workflow/sla-check"): "admin",
    ("GET", "/api/workflow/approvals"): "admin",
    ("POST", "/api/workflow/approvals/{approval_id}/approve"): "admin",
    ("POST", "/api/workflow/approvals/{approval_id}/reject"): "admin",
    ("GET", "/api/automation/rules"): "admin",
    ("POST", "/api/automation/rules"): "admin",
    ("POST", "/api/automation/rules/starter"): "admin",
    ("PATCH", "/api/automation/rules/{rule_id}"): "admin",
    ("DELETE", "/api/automation/rules/{rule_id}"): "admin",
    ("GET", "/api/automation/sla"): "admin",
    ("PUT", "/api/automation/sla"): "admin",
}
ALLOWED = {"open": {"anon", "emp", "agent", "admin"}, "any": {"emp", "agent", "admin"},
           "staff": {"agent", "admin"}, "admin": {"admin"}}
ROLE_HEADERS = {"emp": "emp1", "agent": "agent1", "admin": "admin"}


def _operations():
    return {(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops}


def _fill(path):
    # A well-formed id that does not exist: an allowed caller gets 404/422, never 401/403.
    import re
    return re.sub(r"\{[^}]+\}", "999999", path)


def test_every_endpoint_is_in_the_access_matrix():
    """A new endpoint fails here until its access rule is written down (and therefore tested)."""
    actual = _operations()
    assert actual - set(MATRIX) == set(), f"endpoints with no access rule: {sorted(actual - set(MATRIX))}"
    assert set(MATRIX) - actual == set(), f"matrix lists endpoints that no longer exist: {sorted(set(MATRIX) - actual)}"


def test_openapi_marks_exactly_the_open_endpoints_as_unauthenticated():
    schema = app.openapi()["paths"]
    for (method, path), gate in MATRIX.items():
        has_security = bool(schema[path][method.lower()].get("security"))
        assert has_security == (gate != "open"), f"{method} {path}"


PROBES = [(m, p) for (m, p), g in sorted(MATRIX.items()) if g != "open"]


@pytest.mark.parametrize("method,path", PROBES)
def test_anonymous_callers_get_401(client, method, path):
    r = client.request(method, _fill(path))
    assert r.status_code == 401, f"{method} {path} -> {r.status_code}"


@pytest.mark.parametrize("method,path", PROBES)
@pytest.mark.parametrize("role", ["emp", "agent", "admin"])
def test_each_role_is_allowed_or_refused_exactly_as_the_matrix_says(client, people, method, path, role):
    gate = MATRIX[(method, path)]
    headers = people[ROLE_HEADERS[role]]
    r = client.request(method, _fill(path), headers=headers, json={})
    if role in ALLOWED[gate]:
        assert r.status_code not in (401, 403), f"{role} should reach {method} {path}, got {r.status_code}"
    else:
        assert r.status_code == 403, f"{role} must be refused on {method} {path}, got {r.status_code}"


# ---------------------------------------------------------------------------------------------
# 2. Forged, stale and malformed credentials
# ---------------------------------------------------------------------------------------------
def _b64(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def test_unsigned_alg_none_token_is_rejected(client, people, db):
    token = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64({'sub': str(uid(db, 'admin@t.com'))})}."
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_tampered_payload_keeps_the_old_signature_and_is_rejected(client, people, db):
    good = people["emp1"]["Authorization"].split()[1]
    header, _payload, signature = good.split(".")
    forged_payload = _b64({"sub": str(uid(db, "admin@t.com")), "exp": 4102444800})
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {header}.{forged_payload}.{signature}"})
    assert r.status_code == 401


def test_token_signed_with_a_different_algorithm_family_is_rejected(client, people, db):
    claims = {"sub": str(uid(db, "admin@t.com")), "exp": datetime.now(timezone.utc) + timedelta(hours=1)}
    token = jwt.encode(claims, get_settings().secret_key, algorithm="HS512")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


@pytest.mark.parametrize("sub", ["abc", "", "1.5", "-1", "0", "99999999", "1; DROP TABLE users"])
def test_odd_subject_claims_are_rejected_cleanly(client, people, sub):
    claims = {"sub": sub, "exp": datetime.now(timezone.utc) + timedelta(hours=1)}
    token = jwt.encode(claims, get_settings().secret_key, algorithm="HS256")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_token_without_expiry_still_fails_or_is_bounded(client, people, db):
    token = jwt.encode({"sub": str(uid(db, "emp1@t.com"))}, get_settings().secret_key, algorithm="HS256")
    # A token with no `exp` is one we never issue. It must not become a permanent credential.
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, "tokens without an expiry must not be accepted"


@pytest.mark.parametrize("header", ["Bearer", "Bearer ", "bearer", "Basic abc", "Token abc", "Bearer a b"])
def test_malformed_authorization_headers_are_rejected(client, people, header):
    assert client.get("/api/auth/me", headers={"Authorization": header}).status_code == 401


def test_role_change_takes_effect_on_the_next_request(client, people, db):
    """Tokens carry only the user id, so demoting someone cannot be bypassed with an old token."""
    assert client.get("/api/users/agents", headers=people["agent1"]).status_code == 200
    r = client.patch(f"/api/users/{uid(db, 'agent1@t.com')}", headers=people["admin"], json={"role": "employee"})
    assert r.status_code == 200
    assert client.get("/api/users/agents", headers=people["agent1"]).status_code == 403


def test_deactivation_takes_effect_on_the_next_request(client, people, db):
    r = client.patch(f"/api/users/{uid(db, 'emp1@t.com')}", headers=people["admin"], json={"is_active": False})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=people["emp1"]).status_code == 401


# ---------------------------------------------------------------------------------------------
# 3. Mass assignment: clients cannot set fields they do not own
# ---------------------------------------------------------------------------------------------
def test_employee_cannot_set_server_owned_fields_when_creating_a_ticket(client, people, db):
    r = client.post("/api/tickets", headers=people["emp1"], json={
        "title": "Mouse stopped working", "description": "The USB mouse is not detected at all.",
        "status": "closed", "priority": "Critical", "assignee_id": uid(db, "agent2@t.com"),
        "requester_id": uid(db, "emp2@t.com"), "escalated": True, "category_source": "automation",
        "sla_due_at": "2000-01-01T00:00:00", "escalation_level": 3, "id": 777,
    })
    assert r.status_code == 201, r.text
    db.expire_all()
    t = db.get(Ticket, r.json()["id"])
    assert t.id != 777
    assert t.requester_id == uid(db, "emp1@t.com")
    assert t.status == "open"
    assert t.assignee_id is None
    assert t.escalated is False and t.escalation_level == 0
    assert t.priority != "Critical"
    assert t.assignee_source != "human" and t.priority_source != "human"
    assert t.sla_due_at is None or t.sla_due_at.year > 2020


def test_employee_cannot_change_a_ticket_in_any_way(client, people):
    t = make_ticket(client, people["emp1"])
    for body in ({"status": "closed"}, {"priority": "Low"}, {"assignee_id": None}, {"category": "Network"}):
        assert client.patch(f"/api/tickets/{t['id']}", headers=people["emp1"], json=body).status_code == 403


def test_employee_cannot_write_internal_notes_even_by_asking(client, people):
    t = make_ticket(client, people["emp1"])
    r = client.post(f"/api/tickets/{t['id']}/comments", headers=people["emp1"], json={"body": "sneaky", "is_internal": True})
    assert r.status_code == 201
    assert r.json()["is_internal"] is False


def test_user_update_ignores_fields_it_does_not_declare(client, people, db):
    emp = uid(db, "emp1@t.com")
    before = client.get("/api/users", headers=people["admin"]).json()
    r = client.patch(f"/api/users/{emp}", headers=people["admin"],
                     json={"full_name": "New Name", "password_hash": "x", "email": "evil@t.com", "id": 1})
    assert r.status_code == 200
    after = {u["id"]: u for u in client.get("/api/users", headers=people["admin"]).json()}
    assert after[emp]["email"] == "emp1@t.com" and after[emp]["id"] == emp
    assert client.post("/api/auth/login", data={"username": "emp1@t.com", "password": "x"}).status_code == 401
    assert len(before) == len(after)


def test_admin_cannot_create_a_user_with_an_invented_role(client, people):
    r = client.post("/api/users", headers=people["admin"], json={
        "email": "x@t.com", "full_name": "X", "password": "Passw0rd!", "role": "superuser"})
    assert r.status_code == 422


# ---------------------------------------------------------------------------------------------
# 4. One user can never reach another user's data
# ---------------------------------------------------------------------------------------------
def test_employee_cannot_touch_another_employees_ticket(client, people):
    t = make_ticket(client, people["emp1"])
    tid = t["id"]
    h = people["emp2"]
    assert client.get(f"/api/tickets/{tid}", headers=h).status_code == 404
    assert client.post(f"/api/tickets/{tid}/comments", headers=h, json={"body": "hi"}).status_code == 404
    assert tid not in [x["id"] for x in client.get("/api/tickets", headers=h).json()["items"]]
    assert client.get("/api/tickets", headers=h, params={"q": t["title"]}).json()["total"] == 0
    assert client.get("/api/tickets/stats", headers=h).json()["total"] == 0


def test_agent_cannot_touch_a_ticket_assigned_to_another_agent(client, people, db):
    t = make_ticket(client, people["emp1"])
    client.patch(f"/api/tickets/{t['id']}", headers=people["admin"], json={"assignee_id": uid(db, "agent2@t.com")})
    h = people["agent1"]
    for method, path, body in (
        ("GET", f"/api/tickets/{t['id']}", None),
        ("PATCH", f"/api/tickets/{t['id']}", {"status": "closed"}),
        ("POST", f"/api/tickets/{t['id']}/comments", {"body": "x"}),
        ("POST", f"/api/tickets/{t['id']}/escalate", {"reason": "because"}),
        ("GET", f"/api/tickets/{t['id']}/assist", None),
        ("POST", f"/api/tickets/{t['id']}/automation/run", None),
    ):
        r = client.request(method, path, headers=h, json=body)
        assert r.status_code == 404, f"{method} {path} -> {r.status_code}"


def test_a_conversation_belongs_to_the_person_who_started_it(client, people):
    c = client.post("/api/chat/ask", headers=people["emp1"], json={"message": "How do I reset my password?"}).json()
    cid = c["conversation_id"]
    assert client.get(f"/api/chat/conversations/{cid}", headers=people["emp1"]).status_code == 200
    for who in ("emp2", "agent1", "admin"):
        assert client.get(f"/api/chat/conversations/{cid}", headers=people[who]).status_code == 404, who
        assert client.post(f"/api/chat/conversations/{cid}/ticket", headers=people[who], json={}).status_code == 404, who


def test_notifications_are_private_even_to_admins(client, people, db):
    make_ticket(client, people["emp1"])
    mine = client.get("/api/notifications", headers=people["emp1"]).json()["items"]
    assert mine, "the requester gets a 'received' notification"
    nid = mine[0]["id"]
    for who in ("emp2", "agent1", "admin"):
        assert client.post(f"/api/notifications/{nid}/read", headers=people[who]).status_code == 404, who
        assert nid not in [n["id"] for n in client.get("/api/notifications", headers=people[who]).json()["items"]]
    assert client.get("/api/notifications", headers=people["emp1"]).json()["unread"] >= 1  # nobody else marked it read


def test_employee_never_receives_staff_only_ticket_fields(client, people):
    t = make_ticket(client, people["emp1"])
    client.post(f"/api/tickets/{t['id']}/comments", headers=people["agent1"], json={"body": "SECRET-NOTE", "is_internal": True})
    detail = client.get(f"/api/tickets/{t['id']}", headers=people["emp1"])
    assert detail.status_code == 200
    body = detail.json()
    assert body.get("sla") is None
    assert "SECRET-NOTE" not in detail.text
    assert not any(c["is_internal"] for c in body["comments"])


# ---------------------------------------------------------------------------------------------
# 5. Hostile-looking input is just data; paging cannot be abused
# ---------------------------------------------------------------------------------------------
INJECTION = ["' OR 1=1 --", "'; DROP TABLE tickets; --", "%", "_", "\\", "<script>alert(1)</script>", "\x00", "a" * 100]


@pytest.mark.parametrize("q", INJECTION)
def test_search_text_is_never_interpreted(client, people, q):
    make_ticket(client, people["emp1"])
    make_ticket(client, people["emp2"], title="Second person's ticket", description="Something else entirely here.")
    r = client.get("/api/tickets", headers=people["emp1"], params={"q": q})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert all(i["requester"]["email"] == "emp1@t.com" for i in items)  # never widens visibility
    assert len(items) <= 1
    assert client.get("/api/tickets", headers=people["emp1"]).status_code == 200  # the table still exists


def test_wildcards_in_search_match_literally(client, people):
    make_ticket(client, people["emp1"], title="Cannot print", description="The printer is jammed again today.")
    assert client.get("/api/tickets", headers=people["emp1"], params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/tickets", headers=people["emp1"], params={"q": "_"}).json()["total"] == 0


@pytest.mark.parametrize("params", [
    {"limit": 0}, {"limit": 100000}, {"limit": -1}, {"offset": -5}, {"limit": "abc"},
    {"status": "bogus"}, {"priority": "Urgent!!"}, {"assignee_id": "x"},
])
def test_invalid_paging_and_filters_are_rejected_not_executed(client, people, params):
    assert client.get("/api/tickets", headers=people["admin"], params=params).status_code == 422


def test_stored_markup_comes_back_as_inert_json_text(client, people):
    payload = "<img src=x onerror=alert(1)>"
    t = make_ticket(client, people["emp1"], title="Markup in the title", description=payload)
    r = client.get(f"/api/tickets/{t['id']}", headers=people["emp1"])
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["description"] == payload  # stored verbatim; React escapes it on render


def test_oversized_and_unicode_text_is_handled(client, people):
    long = client.post("/api/tickets", headers=people["emp1"], json={"title": "t" * 201, "description": "valid description"})
    assert long.status_code == 422
    ok = client.post("/api/tickets", headers=people["emp1"],
                     json={"title": "Écran noir 🖥️ после обновления", "description": "Ça ne démarre plus du tout. 你好"})
    assert ok.status_code == 201


# ---------------------------------------------------------------------------------------------
# 6. Responses do not leak secrets
# ---------------------------------------------------------------------------------------------
FORBIDDEN_KEYS = {"password", "password_hash", "hashed_password", "secret_key", "token_secret"}


def _keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k.lower()
            yield from _keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _keys(v)


def test_no_response_carries_password_material(client, people):
    t = make_ticket(client, people["emp1"])
    urls = ["/api/auth/me", "/api/users", "/api/users/agents", f"/api/tickets/{t['id']}", "/api/tickets",
            "/api/notifications", "/api/health"]
    for url in urls:
        who = "admin" if url != "/api/notifications" else "emp1"
        r = client.get(url, headers=people[who])
        assert r.status_code == 200, url
        assert FORBIDDEN_KEYS.isdisjoint(set(_keys(r.json()))), url
        assert "$2b$" not in r.text, f"{url} contains a bcrypt hash"
        assert get_settings().secret_key not in r.text


def test_health_reveals_no_credentials_only_whether_they_exist(client):
    body = client.get("/api/health").json()
    assert set(body["ibm_credentials_present"].values()) == {False}


def test_login_error_does_not_reveal_whether_the_email_exists(client, people):
    a = client.post("/api/auth/login", data={"username": "emp1@t.com", "password": "wrong-password"})
    b = client.post("/api/auth/login", data={"username": "nobody@t.com", "password": "wrong-password"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_unexpected_server_errors_do_not_leak_a_stack_trace(client, people, monkeypatch):
    from fastapi.testclient import TestClient

    import app.routers.tickets as tickets_router

    def boom(*_a, **_k):
        raise RuntimeError("internal detail: /secret/path/db.sqlite")

    monkeypatch.setattr(tickets_router, "_visibility", boom)
    quiet = TestClient(app, raise_server_exceptions=False)
    r = quiet.get("/api/tickets", headers=people["emp1"])
    assert r.status_code == 500
    assert "secret/path" not in r.text and "Traceback" not in r.text


# ---------------------------------------------------------------------------------------------
# 7. One whole story through the real HTTP API, as three different people
# ---------------------------------------------------------------------------------------------
def test_ticket_lifecycle_end_to_end(client, people, db):
    admin, agent, emp = people["admin"], people["agent1"], people["emp1"]
    # An admin sets up routing; an employee reports a problem.
    assert client.post("/api/automation/rules/starter", headers=admin).status_code in (200, 201)
    t = make_ticket(client, emp, title="VPN keeps disconnecting", description="My VPN drops every few minutes at home.")
    detail = client.get(f"/api/tickets/{t['id']}", headers=admin).json()
    assert detail["category"] == "Network"                      # classified
    assert detail["assignee"] is not None                       # routed
    assert detail["sla"]["state"] in ("on_track", "at_risk")    # SLA started
    runs = client.get("/api/workflow/runs", headers=admin, params={"ticket_id": t["id"]}).json()
    assert runs["items"][0]["workflow"] == "intake" and runs["items"][0]["status"] == "succeeded"

    # The assigned agent works it: a public reply and a private note.
    assignee_headers = people["agent1"] if detail["assignee"]["email"] == "agent1@t.com" else people["agent2"]
    assert client.post(f"/api/tickets/{t['id']}/comments", headers=assignee_headers, json={"body": "Try the wired network."}).status_code == 201
    assert client.post(f"/api/tickets/{t['id']}/comments", headers=assignee_headers,
                       json={"body": "Customer is a VIP, handle carefully", "is_internal": True}).status_code == 201

    # The employee sees the public reply only, and no automation internals.
    seen = client.get(f"/api/tickets/{t['id']}", headers=emp)
    assert "wired network" in seen.text
    assert "VIP" not in seen.text and seen.json()["sla"] is None
    assert client.get("/api/workflow/runs", headers=emp).status_code == 403

    # Resolution closes the SLA clock and is visible to the employee.
    r = client.patch(f"/api/tickets/{t['id']}", headers=assignee_headers, json={"status": "resolved", "resolution_note": "Wired fixed it"})
    assert r.status_code == 200
    final = client.get(f"/api/tickets/{t['id']}", headers=emp).json()
    assert final["status"] == "resolved"
    assert "Wired fixed it" not in json.dumps(final)             # resolution notes stay staff-only
    assert client.get(f"/api/tickets/{t['id']}", headers=admin).json()["sla"]["state"] in ("met", "missed")
