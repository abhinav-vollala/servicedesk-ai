from datetime import datetime, timedelta, timezone

from jose import jwt

from app.config import get_settings
from app.enums import Role
from app.security import ALGORITHM, hash_password, verify_password

from tests.conftest import PASSWORD


def register(client, email="new@t.com", password=PASSWORD):
    return client.post(
        "/api/auth/register",
        json={"email": email, "full_name": "New User", "department": "Ops", "password": password},
    )


def test_register_creates_employee_and_hides_password(client):
    response = register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "employee"
    assert "password" not in body and "password_hash" not in body


def test_register_cannot_choose_role(client):
    response = client.post(
        "/api/auth/register",
        json={"email": "sneaky@t.com", "full_name": "S", "password": PASSWORD, "role": "admin"},
    )
    assert response.status_code == 201
    assert response.json()["role"] == "employee"


def test_register_duplicate_email_conflicts_case_insensitively(client):
    assert register(client, "dup@t.com").status_code == 201
    assert register(client, "DUP@t.com").status_code == 409


def test_register_validation(client):
    assert register(client, password="short").status_code == 422
    assert register(client, email="not-an-email").status_code == 422
    assert register(client, password="x" * 80).status_code == 422  # over bcrypt's 72-byte limit


def test_login_success_and_me(client):
    register(client)
    token = client.post("/api/auth/login", data={"username": "new@t.com", "password": PASSWORD}).json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "new@t.com"


def test_login_wrong_password_and_unknown_user_look_identical(client):
    register(client)
    wrong = client.post("/api/auth/login", data={"username": "new@t.com", "password": "Wrong-pass1"})
    unknown = client.post("/api/auth/login", data={"username": "ghost@t.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_inactive_user_cannot_login_or_use_existing_token(client, make_user, auth):
    user = make_user("gone@t.com")
    headers = auth("gone@t.com")
    user.is_active = False
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert client.post("/api/auth/login", data={"username": "gone@t.com", "password": PASSWORD}).status_code == 401


def test_missing_garbage_and_expired_tokens_rejected(client, make_user):
    user = make_user("tok@t.com")
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    expired = jwt.encode(
        {"sub": str(user.id), "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        get_settings().secret_key,
        algorithm=ALGORITHM,
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_token_signed_with_wrong_key_rejected(client, make_user):
    user = make_user("forged@t.com", Role.employee)
    forged = jwt.encode({"sub": str(user.id), "role": "admin"}, "some-other-key", algorithm=ALGORITHM)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_password_hashing_roundtrip():
    hashed = hash_password("Secret123")
    assert hashed != "Secret123"
    assert verify_password("Secret123", hashed)
    assert not verify_password("secret123", hashed)
