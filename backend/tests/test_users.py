from tests.conftest import PASSWORD


def test_only_admin_can_list_users(client, people):
    assert client.get("/api/users", headers=people["admin"]).status_code == 200
    assert client.get("/api/users", headers=people["agent1"]).status_code == 403
    assert client.get("/api/users", headers=people["emp1"]).status_code == 403
    assert client.get("/api/users").status_code == 401


def test_admin_filters_users_by_role(client, people):
    agents = client.get("/api/users?role=agent", headers=people["admin"]).json()
    assert {u["email"] for u in agents} == {"agent1@t.com", "agent2@t.com"}


def test_admin_creates_agent_who_can_log_in(client, people):
    response = client.post(
        "/api/users",
        headers=people["admin"],
        json={"email": "newagent@t.com", "full_name": "New Agent", "password": PASSWORD, "role": "agent"},
    )
    assert response.status_code == 201
    assert response.json()["role"] == "agent"
    login = client.post("/api/auth/login", data={"username": "newagent@t.com", "password": PASSWORD})
    assert login.status_code == 200


def test_employee_cannot_create_users(client, people):
    response = client.post(
        "/api/users",
        headers=people["emp1"],
        json={"email": "x@t.com", "full_name": "X", "password": PASSWORD, "role": "admin"},
    )
    assert response.status_code == 403


def test_admin_changes_role_and_deactivates(client, people, db):
    users = {u["email"]: u["id"] for u in client.get("/api/users", headers=people["admin"]).json()}
    emp_id = users["emp1@t.com"]
    promoted = client.patch(f"/api/users/{emp_id}", headers=people["admin"], json={"role": "agent"})
    assert promoted.status_code == 200 and promoted.json()["role"] == "agent"
    off = client.patch(f"/api/users/{emp_id}", headers=people["admin"], json={"is_active": False})
    assert off.json()["is_active"] is False
    # The old token stops working immediately.
    assert client.get("/api/auth/me", headers=people["emp1"]).status_code == 401


def test_admin_cannot_demote_or_deactivate_self(client, people):
    me = client.get("/api/auth/me", headers=people["admin"]).json()["id"]
    assert client.patch(f"/api/users/{me}", headers=people["admin"], json={"role": "agent"}).status_code == 400
    assert client.patch(f"/api/users/{me}", headers=people["admin"], json={"is_active": False}).status_code == 400


def test_update_unknown_user_404(client, people):
    assert client.patch("/api/users/9999", headers=people["admin"], json={"full_name": "Z"}).status_code == 404


def test_agents_dropdown_available_to_staff_only(client, people):
    assert len(client.get("/api/users/agents", headers=people["agent1"]).json()) == 2
    assert client.get("/api/users/agents", headers=people["emp1"]).status_code == 403
