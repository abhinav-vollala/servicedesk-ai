import io

from app.ai.rag import is_follow_up
from app.models import Conversation, Ticket, WorkflowEvent
from tests.helpers import PASSWORD_TXT, VPN_PAGES, make_pdf


def seed_kb(client, people):
    for name, data in (("vpn.pdf", make_pdf(VPN_PAGES)), ("passwords.txt", PASSWORD_TXT)):
        assert client.post("/api/kb/documents", headers=people["admin"], files={"file": (name, io.BytesIO(data))}, data={"audience": "all"}).status_code == 201


def ask(client, headers, message, cid=None):
    r = client.post("/api/chat/ask", headers=headers, json={"message": message, "conversation_id": cid})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- multi-turn context
def test_is_follow_up_rule():
    assert is_follow_up("and what about wired?") and is_follow_up("What if it still fails?")
    assert is_follow_up("does that work on it?") and is_follow_up("how about Outlook")
    assert not is_follow_up("How do I reset my password?")  # stands on its own
    assert not is_follow_up("My VPN keeps dropping every few minutes")


def test_follow_up_uses_previous_topic_with_citations(client, people):
    seed_kb(client, people)
    first = ask(client, people["emp1"], "My VPN keeps dropping every few minutes, what should I do?")
    assert first["type"] == "answer" and first["context_used"] is False
    # On its own this message has nothing searchable; with the previous question it finds the VPN page.
    follow = ask(client, people["emp1"], "and what about on a wired connection?", first["conversation_id"])
    assert follow["context_used"] is True and follow["type"] == "answer"
    assert follow["citations"][0]["document_name"] == "vpn.pdf" and follow["citations"][0]["page_number"] == 2


def test_follow_up_chain_keeps_the_original_topic(client, people):
    seed_kb(client, people)
    a = ask(client, people["emp1"], "My VPN keeps dropping every few minutes")
    b = ask(client, people["emp1"], "and with a wired connection?", a["conversation_id"])
    c = ask(client, people["emp1"], "what about after that?", a["conversation_id"])
    assert b["context_used"] and c["context_used"] and c["type"] == "answer"
    assert c["citations"][0]["document_name"] == "vpn.pdf"


def test_new_topic_is_not_polluted_by_previous_topic(client, people):
    seed_kb(client, people)
    a = ask(client, people["emp1"], "My VPN keeps dropping every few minutes")
    b = ask(client, people["emp1"], "How do I reset a forgotten password?", a["conversation_id"])
    assert b["context_used"] is False and b["citations"][0]["document_name"] == "passwords.txt"


def test_follow_up_still_abstains_when_nothing_matches(client, people):
    seed_kb(client, people)
    a = ask(client, people["emp1"], "What is the best pizza topping in Naples?")
    b = ask(client, people["emp1"], "and what about in Rome?", a["conversation_id"])
    assert b["type"] == "no_answer" and b["citations"] == []


def test_follow_up_context_is_private_to_the_conversation(client, people):
    seed_kb(client, people)
    ask(client, people["emp1"], "My VPN keeps dropping every few minutes")
    other = ask(client, people["emp2"], "and what about on a wired connection?")  # a different user, new conversation
    assert other["context_used"] is False and other["type"] != "answer"


# ---------------------------------------------------------------- conversation -> ticket
def test_ticket_from_conversation_carries_transcript_and_links_back(client, people, db):
    seed_kb(client, people)
    a = ask(client, people["emp1"], "My VPN keeps dropping every few minutes, what should I do?")
    cid = a["conversation_id"]
    r = client.post(f"/api/chat/conversations/{cid}/ticket", headers=people["emp1"], json={})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["ticket_number"].startswith("TKT-") and t["category"] == "Network"
    assert t["requester"]["email"] == "emp1@t.com" and t["status"] == "open"
    assert "Employee: My VPN keeps dropping" in t["description"] and "vpn.pdf p.2" in t["description"]
    assert db.get(Conversation, cid).status == "ticketed"
    assert db.get(Ticket, t["id"]).conversation_id == cid
    assert db.query(WorkflowEvent).filter_by(ticket_id=t["id"], step="ticket_created").count() == 1
    convo = client.get(f"/api/chat/conversations/{cid}", headers=people["emp1"]).json()
    assert convo["status"] == "ticketed" and convo["ticket_id"] == t["id"]


def test_second_ticket_from_same_conversation_is_refused(client, people, db):
    seed_kb(client, people)
    cid = ask(client, people["emp1"], "How do I reset a forgotten password?")["conversation_id"]
    assert client.post(f"/api/chat/conversations/{cid}/ticket", headers=people["emp1"], json={}).status_code == 201
    assert client.post(f"/api/chat/conversations/{cid}/ticket", headers=people["emp1"], json={}).status_code == 409
    assert db.query(Ticket).count() == 1


def test_only_the_owner_can_create_a_ticket_from_a_conversation(client, people, db):
    seed_kb(client, people)
    cid = ask(client, people["emp1"], "How do I reset a forgotten password?")["conversation_id"]
    for who in ("emp2", "agent1", "admin"):
        assert client.post(f"/api/chat/conversations/{cid}/ticket", headers=people[who], json={}).status_code == 404
    assert db.query(Ticket).count() == 0 and db.get(Conversation, cid).status != "ticketed"
    assert client.post("/api/chat/conversations/999/ticket", headers=people["emp1"], json={}).status_code == 404


def test_custom_title_category_and_validation(client, people):
    seed_kb(client, people)
    cid = ask(client, people["emp1"], "What is the best pizza topping in Naples?")["conversation_id"]
    bad = client.post(f"/api/chat/conversations/{cid}/ticket", headers=people["emp1"], json={"title": "x"})
    assert bad.status_code == 422
    ok = client.post(f"/api/chat/conversations/{cid}/ticket", headers=people["emp1"], json={"title": "Need a human", "category": "Software"})
    assert ok.status_code == 201 and ok.json()["title"] == "Need a human" and ok.json()["category"] == "Software"
    assert "assistant cited no sources" in ok.json()["description"].lower() or "cited no sources" in ok.json()["description"]


def test_long_transcripts_are_truncated_to_the_ticket_limit(client, people):
    seed_kb(client, people)
    cid = None
    for i in range(12):
        cid = ask(client, people["emp1"], f"{'My VPN keeps dropping every few minutes. ' * 20}question {i}", cid)["conversation_id"]
    t = client.post(f"/api/chat/conversations/{cid}/ticket", headers=people["emp1"], json={}).json()
    assert len(t["description"]) <= 5000
