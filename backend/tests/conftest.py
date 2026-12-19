import os

# Tests must never download or load the neural model: force the fast, deterministic lexical embedder.
os.environ.setdefault("EMBEDDER", "lexical")

import pytest  # noqa: E402
from fastapi.testclient import TestClient
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.ai.stack import build_local_stack  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.database import Base, enable_sqlite_foreign_keys, get_db  # noqa: E402
from app.deps import get_stack  # noqa: E402
from app.enums import Role  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = "Passw0rd!"


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch):
    """bcrypt is deliberately slow; use the minimum cost in tests so the suite stays quick."""
    import bcrypt

    real_gensalt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda *a, **k: real_gensalt(rounds=4))


@pytest.fixture
def db():
    """A fresh in-memory database for every test (never touches the real one)."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    enable_sqlite_foreign_keys(engine)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def stack(tmp_path, monkeypatch):
    """The local AI stack with the lexical embedder, writing uploads to a temp folder."""
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path / "uploads"))
    return build_local_stack("lexical")


@pytest.fixture
def client(db, stack):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_stack] = lambda: stack
    # No `with` block on purpose: that would run the startup hook against the real database.
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(db):
    def _make(email: str, role: Role = Role.employee, name: str | None = None, active: bool = True) -> User:
        user = User(
            email=email,
            full_name=name or email.split("@")[0],
            password_hash=hash_password(PASSWORD),
            role=role.value,
            is_active=active,
        )
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture
def auth(client):
    """auth("a@x.com") -> {"Authorization": "Bearer ..."} by really logging in."""

    def _auth(email: str) -> dict:
        response = client.post("/api/auth/login", data={"username": email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _auth


@pytest.fixture
def people(make_user, auth):
    """One of each role, plus a second employee and second agent. Returns headers by name."""
    make_user("admin@t.com", Role.admin)
    make_user("agent1@t.com", Role.agent)
    make_user("agent2@t.com", Role.agent)
    make_user("emp1@t.com", Role.employee)
    make_user("emp2@t.com", Role.employee)
    return {name: auth(f"{name}@t.com") for name in ("admin", "agent1", "agent2", "emp1", "emp2")}
