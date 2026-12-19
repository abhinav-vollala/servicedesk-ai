import io

from sqlalchemy import create_engine, inspect, text

from app.migrations import add_missing_columns
from tests.helpers import PASSWORD_TXT, STAFF_TXT, VPN_PAGES, make_pdf


def seed_kb(client, people):
    for name, data, audience in (
        ("vpn.pdf", make_pdf(VPN_PAGES), "all"),
        ("passwords.txt", PASSWORD_TXT, "all"),
        ("oncall.txt", STAFF_TXT, "staff"),
    ):
        r = client.post("/api/kb/documents", headers=people["admin"],
                        files={"file": (name, io.BytesIO(data))}, data={"audience": audience})
        assert r.status_code == 201, r.text


def ask(client, headers, message, conversation_id=None):
    return client.post("/api/chat/ask", headers=headers, json={"message": message, "conversation_id": conversation_id})


def test_employee_gets_cited_answer(client, people):
    seed_kb(client, people)
    r = ask(client, people["emp1"], "My VPN keeps dropping every few minutes, what should I do?")
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "answer" and body["citations"][0]["document_name"] == "vpn.pdf"
    assert body["citations"][0]["page_number"] == 2
    assert body["points"][0]["citations"] == [1]
    assert body["ai"]["mode"] == "local" and "Local" in body["ai"]["mode_label"]
    assert body["category"] == "Network"


def test_unknown_topic_returns_not_enough_information(client, people):
    seed_kb(client, people)
    body = ask(client, people["emp1"], "What is the best pizza topping in Naples?").json()
    assert body["type"] == "no_answer" and body["citations"] == []
    assert "does not contain enough information" in body["answer"]


def test_employee_cannot_extract_staff_document_through_chat(client, people):
    seed_kb(client, people)
    body = ask(client, people["emp1"], "Who is the on-call engineer to page for a Critical outage?").json()
    assert body["type"] == "no_answer" and "555-0142" not in str(body)
    # Even when a question brushes past a public document, no staff-only content or citation appears.
    sneaky = ask(client, people["emp1"], "Who do I page for a Critical outage within 15 minutes?").json()
    assert "555-0142" not in str(sneaky) and all(c["document_name"] != "oncall.txt" for c in sneaky["citations"])
    agent = ask(client, people["agent1"], "Who do I page for a Critical outage within 15 minutes?").json()
    assert agent["type"] == "answer" and agent["citations"][0]["document_name"] == "oncall.txt"


def test_clarification_flow_uses_both_messages(client, people):
    seed_kb(client, people)
    first = ask(client, people["emp1"], "it is broken").json()
    assert first["type"] == "clarification" and first["follow_up"]
    second = ask(client, people["emp1"], "my VPN drops every few minutes", first["conversation_id"]).json()
    assert second["type"] == "answer" and second["conversation_id"] == first["conversation_id"]


def test_conversation_is_persisted_and_private(client, people):
    seed_kb(client, people)
    cid = ask(client, people["emp1"], "How do I reset a forgotten password?").json()["conversation_id"]
    convo = client.get(f"/api/chat/conversations/{cid}", headers=people["emp1"])
    assert convo.status_code == 200
    messages = convo.json()["messages"]
    assert [m["sender"] for m in messages] == ["user", "assistant"]
    assert messages[1]["citations"] and messages[1]["type"] == "answer"
    # Another user must not read it, nor continue it. 404, not 403, so ids are not revealed.
    assert client.get(f"/api/chat/conversations/{cid}", headers=people["emp2"]).status_code == 404
    assert client.get(f"/api/chat/conversations/{cid}", headers=people["admin"]).status_code == 404
    assert ask(client, people["emp2"], "hello there friend", cid).status_code == 404


def test_chat_input_validation(client, people):
    assert ask(client, people["emp1"], "").status_code == 422
    assert ask(client, people["emp1"], "   ").status_code == 422
    assert ask(client, people["emp1"], "x" * 1001).status_code == 422


def test_chat_status_has_no_secrets_and_labels_mode(client, people):
    body = client.get("/api/chat/status", headers=people["emp1"]).json()
    assert body["mode"] == "local" and "embedder" in body
    assert "key" not in str(body).lower().replace("keyword", "")


def test_ibm_mode_is_refused_not_faked(client, people, monkeypatch):
    """AI_MODE=ibm must produce a clear 503, never a silent local answer labelled as IBM."""
    from app.ai.stack import get_ai_stack
    from app.config import get_settings
    from app.deps import get_stack
    from app.main import app

    app.dependency_overrides.pop(get_stack, None)  # exercise the real dependency
    monkeypatch.setattr(get_settings(), "ai_mode", "ibm")
    get_ai_stack.cache_clear()
    try:
        r = ask(client, people["emp1"], "How do I reset my password?")
        assert r.status_code == 503 and "not implemented" in r.json()["detail"]
    finally:
        get_ai_stack.cache_clear()


# ---------- migrations helper ----------
def test_add_missing_columns_upgrades_an_old_database():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE kb_documents (id INTEGER PRIMARY KEY, filename VARCHAR(255), file_type VARCHAR(10), "
                          "status VARCHAR(20), chunk_count INTEGER, uploaded_by INTEGER, created_at DATETIME)"))
    added = add_missing_columns(engine)
    assert "kb_documents.content_hash" in added and "kb_documents.audience" in added
    cols = {c["name"] for c in inspect(engine).get_columns("kb_documents")}
    assert {"size_bytes", "page_count", "embedding_model", "stored_name"} <= cols
    assert add_missing_columns(engine) == []  # idempotent
