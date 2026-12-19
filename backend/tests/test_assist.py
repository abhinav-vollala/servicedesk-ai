import io

import pytest

from app.ai import assist
from app.ai.redact import redact
from app.enums import Role
from app.models import AiSuggestion, Ticket, TicketComment, TicketEmbedding, User, WorkflowEvent
from tests.helpers import PASSWORD_TXT, STAFF_TXT, VPN_PAGES, make_pdf


def seed_kb(client, people):
    for name, data, audience in (
        ("vpn.pdf", make_pdf(VPN_PAGES), "all"),
        ("passwords.txt", PASSWORD_TXT, "all"),
        ("oncall.txt", STAFF_TXT, "staff"),
    ):
        r = client.post("/api/kb/documents", headers=people["admin"], files={"file": (name, io.BytesIO(data))}, data={"audience": audience})
        assert r.status_code == 201, r.text


def make_ticket(client, headers, title, description, category="Other"):
    r = client.post("/api/tickets", headers=headers, json={"title": title, "description": description, "category": category})
    assert r.status_code == 201, r.text
    return r.json()


def user_id(db, email):
    return db.query(User).filter(User.email == email).one().id


def resolve(client, headers, ticket_id, note=None):
    body = {"status": "resolved"}
    if note is not None:
        body["resolution_note"] = note
    r = client.patch(f"/api/tickets/{ticket_id}", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def vpn_ticket(client, people):
    seed_kb(client, people)
    return make_ticket(client, people["emp1"], "VPN keeps disconnecting",
                       "My VPN keeps dropping every few minutes when I work from home.", "Network")


# ---------------------------------------------------------------- permissions
def test_employee_cannot_use_any_assist_endpoint(client, people, vpn_ticket):
    h, tid = people["emp1"], vpn_ticket["id"]  # even the requester of the ticket
    assert client.get(f"/api/tickets/{tid}/assist", headers=h).status_code == 403
    assert client.post(f"/api/tickets/{tid}/assist/reply", headers=h, json={}).status_code == 403
    assert client.post(f"/api/tickets/{tid}/assist/apply-triage", headers=h, json={"apply_category": True}).status_code == 403
    assert client.post(f"/api/tickets/{tid}/suggestions/1/approve", headers=h, json={}).status_code == 403
    assert client.post(f"/api/tickets/{tid}/suggestions/1/reject", headers=h, json={"reason": "nope"}).status_code == 403


def test_unauthenticated_assist_rejected(client, people, vpn_ticket):
    assert client.get(f"/api/tickets/{vpn_ticket['id']}/assist").status_code == 401


def test_agent_cannot_assist_ticket_assigned_to_someone_else(client, people, vpn_ticket, db):
    client.patch(f"/api/tickets/{vpn_ticket['id']}", headers=people["agent1"], json={"assignee_id": user_id(db, "agent1@t.com")})
    tid = vpn_ticket["id"]
    assert client.get(f"/api/tickets/{tid}/assist", headers=people["agent1"]).status_code == 200
    # agent2 cannot see it, so cannot assist, draft, approve or apply triage either (404, not 403)
    assert client.get(f"/api/tickets/{tid}/assist", headers=people["agent2"]).status_code == 404
    assert client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent2"], json={}).status_code == 404
    assert client.post(f"/api/tickets/{tid}/assist/apply-triage", headers=people["agent2"], json={"apply_category": True}).status_code == 404
    assert client.get(f"/api/tickets/{tid}/assist", headers=people["admin"]).status_code == 200


def test_suggestion_must_belong_to_the_ticket(client, people, vpn_ticket):
    other = make_ticket(client, people["emp2"], "Another VPN problem", "VPN will not connect at all today.")
    s = client.post(f"/api/tickets/{vpn_ticket['id']}/assist/reply", headers=people["agent1"], json={}).json()
    r = client.post(f"/api/tickets/{other['id']}/suggestions/{s['id']}/approve", headers=people["agent1"], json={})
    assert r.status_code == 404


# ---------------------------------------------------------------- summary, triage
def test_bundle_has_summary_triage_kb_and_citations(client, people, vpn_ticket):
    r = client.get(f"/api/tickets/{vpn_ticket['id']}/assist", headers=people["agent1"])
    assert r.status_code == 200
    b = r.json()
    assert "VPN keeps disconnecting" in b["summary"] and "No public updates" in b["summary"]
    assert b["triage"]["category"] == "Network" and b["triage"]["category_confident"] is True
    assert "vpn" in b["triage"]["category_explanation"].lower()
    assert b["kb"]["found"] is True and b["kb"]["articles"][0]["document_name"] == "vpn.pdf"
    assert b["kb"]["articles"][0]["page_number"] == 2 and b["kb"]["steps"][0]["citations"] == [1]
    assert b["ai"]["mode"] == "local"


def test_low_confidence_triage_is_flagged_and_cannot_be_applied(client, people):
    t = make_ticket(client, people["emp1"], "Something is wrong", "It just does not work properly lately.")
    b = client.get(f"/api/tickets/{t['id']}/assist", headers=people["agent1"]).json()
    assert b["triage"]["category_confident"] is False and b["triage"]["priority_confident"] is False
    assert "person should" in b["triage"]["category_explanation"] or "triage this" in b["triage"]["category_explanation"]
    r = client.post(f"/api/tickets/{t['id']}/assist/apply-triage", headers=people["agent1"], json={"apply_category": True})
    assert r.status_code == 409
    after = client.get(f"/api/tickets/{t['id']}", headers=people["agent1"]).json()
    assert after["category"] == "Other" and after["priority"] == "Medium"  # nothing changed


def test_apply_confident_triage_updates_ticket_and_audits(client, people, db):
    t = make_ticket(client, people["emp1"], "Server down", "The whole office has no internet and production is affected, urgent.")
    r = client.post(f"/api/tickets/{t['id']}/assist/apply-triage", headers=people["agent1"], json={"apply_category": True, "apply_priority": True})
    assert r.status_code == 200 and r.json()["category"] == "Network" and r.json()["priority"] == "Critical"
    assert db.query(WorkflowEvent).filter_by(ticket_id=t["id"], step="ai_triage_applied").count() == 1
    assert client.post(f"/api/tickets/{t['id']}/assist/apply-triage", headers=people["agent1"], json={}).status_code == 400


def test_summary_ignores_internal_notes(client, people, vpn_ticket):
    client.post(f"/api/tickets/{vpn_ticket['id']}/comments", headers=people["agent1"], json={"body": "Looking into it now."})
    # The internal note is the NEWEST comment, so a summary that read it would surface it as "latest".
    client.post(f"/api/tickets/{vpn_ticket['id']}/comments", headers=people["agent1"], json={"body": "SECRETNOTE do not share", "is_internal": True})
    b = client.get(f"/api/tickets/{vpn_ticket['id']}/assist", headers=people["agent1"]).json()
    assert "SECRETNOTE" not in str(b) and "Looking into it" in b["summary"]


# ---------------------------------------------------------------- drafts
def test_reply_draft_is_cited_and_not_posted(client, people, vpn_ticket):
    r = client.post(f"/api/tickets/{vpn_ticket['id']}/assist/reply", headers=people["agent1"], json={})
    assert r.status_code == 201
    s = r.json()
    assert s["status"] == "pending" and s["grounded"] is True
    assert "wired connection" in s["draft_text"] and "vpn.pdf, page 2" in s["draft_text"]
    assert s["citations"][0]["document_name"] == "vpn.pdf" and s["citations"][0]["page_number"] == 2
    assert s["draft_text"].startswith("Hi emp1,") and "Kind regards,\nagent1" in s["draft_text"]
    detail = client.get(f"/api/tickets/{vpn_ticket['id']}", headers=people["agent1"]).json()
    assert detail["comments"] == []  # nothing was sent
    # employees do not see drafts anywhere
    assert "draft" not in str(client.get(f"/api/tickets/{vpn_ticket['id']}", headers=people["emp1"]).json()).lower()


def test_draft_without_kb_match_abstains_and_asks_for_detail(client, people):
    seed_kb(client, people)
    t = make_ticket(client, people["emp1"], "Pizza topping", "What is the best pizza topping in Naples?")
    s = client.post(f"/api/tickets/{t['id']}/assist/reply", headers=people["agent1"], json={}).json()
    assert s["grounded"] is False and s["citations"] == []
    assert "could not find a documented fix" in s["draft_text"] and "do not want to guess" in s["draft_text"]
    assert "not find" in s["note"] or "No relevant" in s["note"]


def test_draft_never_contains_staff_only_documents(client, people):
    seed_kb(client, people)
    t = make_ticket(client, people["emp1"], "Critical outage", "Who do I page for a Critical outage within 15 minutes?")
    b = client.get(f"/api/tickets/{t['id']}/assist", headers=people["agent1"]).json()
    assert any(a["document_name"] == "oncall.txt" for a in b["kb"]["articles"])  # the agent panel may use staff docs
    s = client.post(f"/api/tickets/{t['id']}/assist/reply", headers=people["agent1"], json={}).json()
    assert "oncall.txt" not in str(s) and "555-0142" not in s["draft_text"]  # the public draft must not


def test_draft_never_contains_internal_notes(client, people, vpn_ticket):
    client.post(f"/api/tickets/{vpn_ticket['id']}/comments", headers=people["agent1"], json={"body": "INTERNALMARKER vpn dropping root cause is the firewall", "is_internal": True})
    s = client.post(f"/api/tickets/{vpn_ticket['id']}/assist/reply", headers=people["agent1"], json={"hint": "on a laptop"}).json()
    assert "INTERNALMARKER" not in str(s)


def test_regenerate_supersedes_previous_pending_draft(client, people, vpn_ticket):
    first = client.post(f"/api/tickets/{vpn_ticket['id']}/assist/reply", headers=people["agent1"], json={}).json()
    second = client.post(f"/api/tickets/{vpn_ticket['id']}/assist/reply", headers=people["agent1"], json={"tone": "concise"}).json()
    assert second["regenerated_from"] == first["id"] and len(second["draft_text"]) < len(first["draft_text"])
    history = client.get(f"/api/tickets/{vpn_ticket['id']}/assist", headers=people["agent1"]).json()["suggestions"]
    assert {s["id"]: s["status"] for s in history} == {first["id"]: "superseded", second["id"]: "pending"}
    # a superseded draft cannot be approved
    assert client.post(f"/api/tickets/{vpn_ticket['id']}/suggestions/{first['id']}/approve", headers=people["agent1"], json={}).status_code == 409


# ---------------------------------------------------------------- approve / reject
def test_approve_publishes_exact_draft_as_public_comment_by_approver(client, people, vpn_ticket, db):
    tid = vpn_ticket["id"]
    s = client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent1"], json={}).json()
    r = client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent2"], json={})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["reviewed_by"]["email"] == "agent2@t.com"
    comments = client.get(f"/api/tickets/{tid}", headers=people["emp1"]).json()["comments"]  # visible to the employee
    assert len(comments) == 1 and comments[0]["body"] == s["draft_text"].strip()
    assert comments[0]["is_internal"] is False and comments[0]["author"]["email"] == "agent2@t.com"
    assert r.json()["published_comment_id"] == comments[0]["id"]
    assert db.query(WorkflowEvent).filter_by(ticket_id=tid, step="ai_reply_approved").count() == 1


def test_edited_approval_publishes_the_edited_text(client, people, vpn_ticket):
    tid = vpn_ticket["id"]
    s = client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent1"], json={}).json()
    r = client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent1"], json={"text": "  Hi, please restart the VPN client.  "})
    assert r.json()["status"] == "edited" and r.json()["edited_text"] == "Hi, please restart the VPN client."
    body = client.get(f"/api/tickets/{tid}", headers=people["emp1"]).json()["comments"][0]["body"]
    assert body == "Hi, please restart the VPN client." and r.json()["draft_text"] == s["draft_text"]  # original preserved


def test_double_approval_is_rejected_and_publishes_once(client, people, vpn_ticket, db):
    tid = vpn_ticket["id"]
    s = client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent1"], json={}).json()
    url = f"/api/tickets/{tid}/suggestions/{s['id']}/approve"
    assert client.post(url, headers=people["agent1"], json={}).status_code == 200
    assert client.post(url, headers=people["agent1"], json={}).status_code == 409
    assert client.post(url, headers=people["admin"], json={"text": "different"}).status_code == 409
    assert db.query(TicketComment).filter_by(ticket_id=tid).count() == 1
    assert client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/reject", headers=people["agent1"], json={"reason": "too late"}).status_code == 409


def test_approval_is_atomic_if_publishing_fails(client, people, vpn_ticket, db, monkeypatch):
    """If the comment cannot be saved, the draft must stay pending: no half-approved state."""
    tid = vpn_ticket["id"]
    s = client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent1"], json={}).json()
    import app.routers.assist as assist_router

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(assist_router, "log_event", boom)  # fails after the claim and the comment insert
    from fastapi.testclient import TestClient
    from app.main import app
    failing = TestClient(app, raise_server_exceptions=False)
    r = failing.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent1"], json={})
    assert r.status_code == 500
    db.expire_all()
    row = db.get(AiSuggestion, s["id"])
    assert row.status == "pending" and row.published_comment_id is None and row.reviewed_by is None
    assert db.query(TicketComment).filter_by(ticket_id=tid).count() == 0
    monkeypatch.undo()
    assert client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent1"], json={}).status_code == 200


def test_blank_edit_rejected(client, people, vpn_ticket):
    s = client.post(f"/api/tickets/{vpn_ticket['id']}/assist/reply", headers=people["agent1"], json={}).json()
    r = client.post(f"/api/tickets/{vpn_ticket['id']}/suggestions/{s['id']}/approve", headers=people["agent1"], json={"text": "   "})
    assert r.status_code == 422


def test_reject_records_reason_and_sends_nothing(client, people, vpn_ticket, db):
    tid = vpn_ticket["id"]
    s = client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent1"], json={}).json()
    assert client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/reject", headers=people["agent1"], json={"reason": ""}).status_code == 422
    r = client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/reject", headers=people["agent1"], json={"reason": "Wrong product"})
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["rejection_reason"] == "Wrong product"
    assert db.query(TicketComment).filter_by(ticket_id=tid).count() == 0
    assert client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent1"], json={}).status_code == 409


# ---------------------------------------------------------------- resolution note
def test_resolution_note_only_on_resolved_tickets_and_hidden_from_employees(client, people):
    t = make_ticket(client, people["emp1"], "VPN keeps disconnecting", "VPN drops every few minutes at home.")
    bad = client.patch(f"/api/tickets/{t['id']}", headers=people["agent1"], json={"resolution_note": "fixed"})
    assert bad.status_code == 400
    resolve(client, people["agent1"], t["id"], "Reinstalled the client.")
    assert client.get(f"/api/tickets/{t['id']}", headers=people["agent1"]).json()["resolution_note"] == "Reinstalled the client."
    assert client.get(f"/api/tickets/{t['id']}", headers=people["emp1"]).json()["resolution_note"] is None
    assert client.patch(f"/api/tickets/{t['id']}", headers=people["emp1"], json={"resolution_note": "x"}).status_code == 403
    assert len(client.patch(f"/api/tickets/{t['id']}", headers=people["agent1"], json={"resolution_note": "y" * 2001}).json()["detail"]) >= 1


def test_resolution_text_falls_back_to_last_public_staff_comment_never_internal(db, make_user):
    emp, agent = make_user("e@x.com", Role.employee), make_user("a@x.com", Role.agent)
    t = Ticket(requester_id=emp.id, title="t", description="d", status="resolved")
    db.add(t)
    db.flush()
    db.add_all([
        TicketComment(ticket_id=t.id, author_id=agent.id, body="PUBLIC fix", is_internal=False),
        TicketComment(ticket_id=t.id, author_id=emp.id, body="thanks employee", is_internal=False),
        TicketComment(ticket_id=t.id, author_id=agent.id, body="INTERNAL secret", is_internal=True),
    ])
    db.commit()
    db.refresh(t)
    assert assist.resolution_text(t) == "PUBLIC fix"  # not the internal note, not the employee's comment
    t.resolution_note = "  Explicit note  "
    assert assist.resolution_text(t) == "Explicit note"  # the note wins when present
    only_internal = Ticket(requester_id=emp.id, title="t2", description="d", status="resolved")
    db.add(only_internal)
    db.flush()
    db.add(TicketComment(ticket_id=only_internal.id, author_id=agent.id, body="INTERNAL only", is_internal=True))
    db.commit()
    db.refresh(only_internal)
    assert assist.resolution_text(only_internal) is None


# ---------------------------------------------------------------- similar tickets: privacy
def make_resolved_history(client, people, db):
    t = make_ticket(
        client, people["emp2"], "VPN drops for emp2@t.com every few minutes",
        "My VPN disconnects every few minutes. Call me on +1 555 123 4567 or emp2@t.com. My password is Hunter22.", "Network",
    )
    client.post(f"/api/tickets/{t['id']}/comments", headers=people["agent2"], json={"body": "INTERNALLEAK the user is a VIP", "is_internal": True})
    resolve(client, people["agent2"], t["id"], "Reinstalled the client for emp2 (agent2@t.com). Call 555-123-4567 if it repeats.")
    return t


def test_similar_tickets_are_redacted_and_leak_nothing(client, people, db):
    make_resolved_history(client, people, db)
    current = make_ticket(client, people["emp1"], "VPN disconnecting", "My VPN keeps disconnecting every few minutes at home.", "Network")
    b = client.get(f"/api/tickets/{current['id']}/assist", headers=people["agent1"]).json()  # agent1 is NOT assigned to the old ticket
    assert len(b["similar"]) == 1
    similar = b["similar"][0]
    assert set(similar) == {"ticket_number", "title", "category", "resolution", "score", "resolved_at"}  # no identity fields at all
    blob = str(similar)
    for forbidden in ("emp2", "agent2", "555", "123 4567", "Hunter22", "INTERNALLEAK", "VIP", "@"):
        assert forbidden not in blob, forbidden
    assert "[email removed]" in similar["title"] and "Reinstalled the client" in similar["resolution"]


def test_similar_tickets_only_include_resolved_with_resolution_and_exclude_self(client, people, db):
    unresolved = make_ticket(client, people["emp2"], "VPN dropping constantly", "My VPN keeps disconnecting every few minutes.", "Network")
    no_note = make_ticket(client, people["emp2"], "VPN disconnecting often", "VPN disconnecting every few minutes at home.", "Network")
    resolve(client, people["agent1"], no_note["id"])  # resolved, but no note and no staff comment
    done = make_ticket(client, people["emp2"], "VPN drops every few minutes", "VPN drops and disconnects every few minutes.", "Network")
    resolve(client, people["agent1"], done["id"], "Reinstalled the VPN client.")
    b = client.get(f"/api/tickets/{done['id']}/assist", headers=people["agent1"]).json()
    assert b["similar"] == []  # itself excluded; the others are unresolved / have no resolution
    other = make_ticket(client, people["emp1"], "VPN keeps disconnecting", "My VPN disconnects every few minutes.", "Network")
    sim = client.get(f"/api/tickets/{other['id']}/assist", headers=people["agent1"]).json()["similar"]
    assert [s["title"] for s in sim] == ["VPN drops every few minutes"]
    assert unresolved["id"] != done["id"]


def test_similar_tickets_unrelated_topics_not_returned(client, people, db):
    t = make_ticket(client, people["emp2"], "Printer offline", "The printer on floor two shows offline.", "Hardware")
    resolve(client, people["agent1"], t["id"], "Re-added the printer by hostname.")
    other = make_ticket(client, people["emp1"], "Forgot password", "I forgot my password and cannot sign in.", "Account and Access")
    assert client.get(f"/api/tickets/{other['id']}/assist", headers=people["agent1"]).json()["similar"] == []


def test_ticket_embeddings_are_cached_and_rebuilt_for_a_new_model(client, people, db, stack):
    t = make_ticket(client, people["emp2"], "VPN drops", "VPN disconnects every few minutes.", "Network")
    resolve(client, people["agent1"], t["id"], "Reinstalled the client.")
    q = make_ticket(client, people["emp1"], "VPN disconnecting", "VPN keeps disconnecting every few minutes.", "Network")
    client.get(f"/api/tickets/{q['id']}/assist", headers=people["agent1"])
    row = db.query(TicketEmbedding).one()
    assert row.embedding_model == stack.embedder.name
    row.embedding_model = "old-model"
    db.commit()
    assert len(client.get(f"/api/tickets/{q['id']}/assist", headers=people["agent1"]).json()["similar"]) == 1
    db.expire_all()
    assert db.query(TicketEmbedding).one().embedding_model == stack.embedder.name  # rebuilt, not duplicated


# ---------------------------------------------------------------- redaction unit tests
def test_redact_covers_the_main_pii_kinds():
    text = "Jane Doe (jane.doe@corp.com, +44 20 7946 0958) from 192.168.1.20 said token: abc123 card 4111111111111111"
    out = redact(text, ["Jane Doe", "Jane", "Doe"])
    for leaked in ("Jane", "Doe", "jane.doe", "7946", "192.168", "abc123", "4111"):
        assert leaked not in out, (leaked, out)


def test_redact_keeps_technical_content_and_handles_empty():
    assert redact("Install version 5.2.1 and open port 443.") == "Install version 5.2.1 and open port 443."
    assert redact(None) == "" and redact("") == ""
    assert "[name removed]" in redact("Ask Ravi.", ["Ravi"]) and "Raviolis" in redact("Raviolis", ["Ravi"])


# ---------------------------------------------------------------- similar tickets: generic-word regression
def test_distinctive_tokens_drop_generic_helpdesk_words():
    tokens = assist.distinctive_tokens("My VPN keeps dropping every few minutes, please help, it is not working")
    assert "vpn" in tokens and any(t.startswith("drop") for t in tokens)
    assert not (tokens & {"keep", "every", "minut", "help", "work", "pleas"})


def test_is_similar_gate_rules():
    min_score = 0.6
    assert assist.is_similar(0.70, 2, min_score)            # two distinctive words, above the cut-off
    assert not assist.is_similar(0.59, 3, min_score)        # below the cut-off, however many words
    assert not assist.is_similar(0.99, 0, min_score)        # no shared subject words: never, even at 0.99
    assert not assist.is_similar(0.66, 1, min_score)        # a lone word is not enough at a middling score...
    assert assist.is_similar(0.76, 1, min_score)            # ...but is when the score is clearly higher
    assert assist.is_similar(min_score + assist.SINGLE_TERM_SCORE_MARGIN, 1, min_score)  # boundary is inclusive


def test_unrelated_ticket_sharing_only_generic_words_is_not_recommended(client, people):
    """Regression: an Outlook password ticket was recommended for a VPN ticket (63% match) purely because both
    say 'every few minutes'."""
    outlook = make_ticket(client, people["emp2"], "Outlook keeps asking for my password",
                          "Outlook prompts for my password every few minutes since I changed it yesterday.", "Email")
    resolve(client, people["agent1"], outlook["id"], "Cleared the saved credentials and signed in again.")
    vpn = make_ticket(client, people["emp1"], "VPN drops every few minutes",
                      "My VPN disconnects every 5-10 minutes when working from home.", "Network")
    assert client.get(f"/api/tickets/{vpn['id']}/assist", headers=people["agent1"]).json()["similar"] == []


def test_generic_words_do_not_block_a_genuine_match(client, people):
    old = make_ticket(client, people["emp2"], "VPN disconnects after ten minutes on home Wi-Fi",
                      "My VPN drops every few minutes on home Wi-Fi.", "Network")
    resolve(client, people["agent1"], old["id"], "Reinstalled the VPN client and recreated the profile.")
    outlook = make_ticket(client, people["emp2"], "Outlook keeps asking for my password",
                          "Outlook prompts for my password every few minutes.", "Email")
    resolve(client, people["agent1"], outlook["id"], "Cleared the saved credentials.")
    vpn = make_ticket(client, people["emp1"], "VPN drops every few minutes",
                      "My VPN disconnects every 5-10 minutes when working from home.", "Network")
    similar = client.get(f"/api/tickets/{vpn['id']}/assist", headers=people["agent1"]).json()["similar"]
    assert [s["title"] for s in similar] == ["VPN disconnects after ten minutes on home Wi-Fi"]  # VPN yes, Outlook no


# ---------------------------------------------------------------- redaction edge cases
from app.ai.redact import NON_NAME_WORDS, known_names  # noqa: E402


def _add_users(db, make_user, *pairs):
    for email, name in pairs:
        make_user(email, Role.employee, name=name)


def test_role_words_in_display_names_are_not_treated_as_names(db, make_user):
    _add_users(db, make_user, ("priya@x.com", "Priya Employee"), ("asha@x.com", "Asha Admin"), ("ravi@x.com", "Ravi Agent"))
    names = known_names(db)
    assert "Priya Employee" in names and "Priya" in names and "Asha" in names and "Ravi" in names
    assert not {"Employee", "Admin", "Agent"} & set(names)
    out = redact("The employee Priya Employee asked the admin Asha Admin and the agent Ravi to look.", names)
    assert out == "The employee [name removed] asked the admin [name removed] and the agent [name removed] to look."


def test_full_name_email_and_local_part_are_always_redacted(db, make_user):
    _add_users(db, make_user, ("jane.doe@corp.com", "Jane Doe"))
    names = known_names(db)
    out = redact("Jane Doe wrote from jane.doe@corp.com; ping jane.doe or Jane or DOE tomorrow.", names)
    for leaked in ("Jane", "Doe", "jane.doe", "corp.com", "DOE"):
        assert leaked not in out, (leaked, out)


def test_names_match_case_insensitively_and_with_punctuation(db, make_user):
    _add_users(db, make_user, ("priya@x.com", "Priya Sharma"))
    names = known_names(db)
    for text in ("priya fixed it", "PRIYA fixed it", "Thanks, Priya!", "Priya's laptop", "(Priya)", "Sharma-Priya"):
        assert "riya" not in redact(text, names).replace("[name removed]", ""), text


def test_names_inside_other_words_are_not_redacted(db, make_user):
    _add_users(db, make_user, ("ravi@x.com", "Ravi Kumar"), ("ann@x.com", "Annabel Lee"))
    names = known_names(db)
    assert redact("Raviolis and Kumarasamy and Leeds", names) == "Raviolis and Kumarasamy and Leeds"


def test_non_ascii_names_are_redacted(db, make_user):
    _add_users(db, make_user, ("jose@x.com", "José García"))
    out = redact("José García and José called; García replied.", known_names(db))
    assert "José" not in out and "García" not in out


def test_short_name_parts_and_stopword_names_do_not_shred_text(db, make_user):
    _add_users(db, make_user, ("al@x.com", "Al Ng"), ("the@x.com", "The Will"))
    names = known_names(db)
    assert "Al" not in names and "Ng" not in names          # shorter than the minimum length
    assert "The" not in names and "the" not in names        # stop words are never names, even as an email local part
    out = redact("Al reset the VPN and will call back.", names)
    assert "the VPN" in out and "Al reset" in out            # ordinary words survive


def test_dates_versions_ports_and_codes_survive_but_phone_numbers_do_not():
    kept = ("On 2026-12-19 (12/19/2026) Windows 10.0.19045.1234 and client 5.2.1 used port 443, error 0x80070005, "
            "Wi-Fi 6, waited 10-15 minutes during 2020-2026 at 10:30.")
    assert redact(kept) == kept
    for phone in ("555-0142", "(555) 123-4567", "+44 20 7946 0958", "+1 555 123 4567", "555.123.4567"):
        assert "[phone removed]" in redact(f"Call {phone} now"), phone


def test_secrets_ips_and_long_numbers_are_removed():
    out = redact("password: Hunter2 token = abc.def api key is sk-12345 from 10.1.2.3, account 123456789012")
    for leaked in ("Hunter2", "abc.def", "sk-12345", "10.1.2.3", "123456789012"):
        assert leaked not in out, (leaked, out)


def test_non_name_word_list_contains_the_seeded_role_words():
    assert {"employee", "admin", "agent"} <= NON_NAME_WORDS


# ---------------------------------------------------------------- closed tickets
def _draft(client, people, tid):
    return client.post(f"/api/tickets/{tid}/assist/reply", headers=people["agent1"], json={}).json()


def _close(client, people, tid):
    assert client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "closed"}).status_code == 200


def test_approving_on_a_closed_ticket_is_refused_and_changes_nothing(client, people, vpn_ticket, db):
    tid = vpn_ticket["id"]
    s = _draft(client, people, tid)
    _close(client, people, tid)
    approvals_before = db.query(WorkflowEvent).filter_by(ticket_id=tid, step="ai_reply_approved").count()
    r = client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent1"], json={})
    assert r.status_code == 409 and "closed" in r.json()["detail"].lower()
    db.expire_all()
    row = db.get(AiSuggestion, s["id"])
    assert row.status == "pending" and row.reviewed_by is None and row.reviewed_at is None
    assert row.published_comment_id is None and row.edited_text is None
    assert db.query(TicketComment).filter_by(ticket_id=tid).count() == 0
    assert db.query(WorkflowEvent).filter_by(ticket_id=tid, step="ai_reply_approved").count() == approvals_before
    # the employee sees nothing new
    assert client.get(f"/api/tickets/{tid}", headers=people["emp1"]).json()["comments"] == []


def test_closed_ticket_refuses_an_edited_approval_and_an_admin_too(client, people, vpn_ticket, db):
    tid = vpn_ticket["id"]
    s = _draft(client, people, tid)
    _close(client, people, tid)
    url = f"/api/tickets/{tid}/suggestions/{s['id']}/approve"
    assert client.post(url, headers=people["agent1"], json={"text": "edited reply"}).status_code == 409
    assert client.post(url, headers=people["admin"], json={}).status_code == 409  # no role may bypass it
    assert db.query(TicketComment).filter_by(ticket_id=tid).count() == 0


def test_the_closed_check_uses_the_stored_status_not_the_request(client, people, vpn_ticket, db):
    """The request body, query string and headers cannot say 'the ticket is open'."""
    tid = vpn_ticket["id"]
    s = _draft(client, people, tid)
    _close(client, people, tid)
    url = f"/api/tickets/{tid}/suggestions/{s['id']}/approve"
    r = client.post(url + "?status=open", headers={**people["agent1"], "X-Ticket-Status": "open"},
                    json={"text": "x", "status": "open", "ticket": {"status": "open"}})
    assert r.status_code == 409
    assert db.query(TicketComment).filter_by(ticket_id=tid).count() == 0


def test_a_draft_left_pending_on_a_closed_ticket_can_still_be_rejected(client, people, vpn_ticket):
    tid = vpn_ticket["id"]
    s = _draft(client, people, tid)
    _close(client, people, tid)
    r = client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/reject", headers=people["agent1"], json={"reason": "Ticket closed"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_reopening_a_closed_ticket_allows_the_same_draft_to_be_approved(client, people, vpn_ticket, db):
    tid = vpn_ticket["id"]
    s = _draft(client, people, tid)
    _close(client, people, tid)
    url = f"/api/tickets/{tid}/suggestions/{s['id']}/approve"
    assert client.post(url, headers=people["agent1"], json={}).status_code == 409
    assert client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "open"}).status_code == 200
    r = client.post(url, headers=people["agent1"], json={})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert db.query(TicketComment).filter_by(ticket_id=tid, is_internal=False).count() == 1


def test_approval_still_works_for_every_status_except_closed(client, people, vpn_ticket, db):
    """Only 'closed' blocks approval; open, in progress, waiting and resolved tickets are unaffected."""
    tid = vpn_ticket["id"]
    for i, status_value in enumerate(("open", "in_progress", "waiting", "resolved")):
        assert client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": status_value}).status_code == 200
        s = _draft(client, people, tid)
        r = client.post(f"/api/tickets/{tid}/suggestions/{s['id']}/approve", headers=people["agent1"], json={})
        assert r.status_code == 200, (status_value, r.text)
        assert db.query(TicketComment).filter_by(ticket_id=tid, is_internal=False).count() == i + 1


def test_existing_comment_endpoint_still_accepts_comments_on_closed_tickets(client, people, vpn_ticket):
    """Documents current behaviour that this change deliberately leaves alone (see docs/AGENT_ASSIST.md)."""
    tid = vpn_ticket["id"]
    _close(client, people, tid)
    r = client.post(f"/api/tickets/{tid}/comments", headers=people["agent1"], json={"body": "manual follow-up", "is_internal": False})
    assert r.status_code == 201
