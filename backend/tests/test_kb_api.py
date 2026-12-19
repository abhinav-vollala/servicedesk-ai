import io
from pathlib import Path

from app.config import get_settings
from app.models import KbChunk, KbDocument
from tests.helpers import PASSWORD_TXT, STAFF_TXT, VPN_PAGES, make_pdf


def upload(client, headers, name, data, audience="all", content_type="application/octet-stream"):
    return client.post(
        "/api/kb/documents", headers=headers,
        files={"file": (name, io.BytesIO(data), content_type)}, data={"audience": audience},
    )


# ---------- ingestion ----------
def test_admin_uploads_pdf_and_gets_page_metadata(client, people, db):
    r = upload(client, people["admin"], "vpn.pdf", make_pdf(VPN_PAGES))
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["status"] == "ready" and doc["page_count"] == 3 and doc["chunk_count"] >= 3
    assert doc["file_type"] == "pdf" and doc["stale"] is False and doc["audience"] == "all"
    pages = {c["page_number"] for c in client.get(f"/api/kb/documents/{doc['id']}/chunks", headers=people["admin"]).json()}
    assert pages == {1, 2, 3}


def test_admin_uploads_txt(client, people):
    r = upload(client, people["admin"], "passwords.txt", PASSWORD_TXT)
    assert r.status_code == 201 and r.json()["file_type"] == "txt"
    chunks = client.get(f"/api/kb/documents/{r.json()['id']}/chunks", headers=people["admin"]).json()
    assert {c["heading"] for c in chunks} == {"Password reset", "Account lockout"}
    assert all(c["page_number"] is None for c in chunks)


def test_rejects_wrong_type(client, people):
    r = upload(client, people["admin"], "malware.exe", b"MZ" + b"x" * 100)
    assert r.status_code == 415


def test_rejects_fake_pdf(client, people):
    r = upload(client, people["admin"], "fake.pdf", b"just some text pretending to be a pdf " * 5)
    assert r.status_code == 415 and "signature" in r.json()["detail"]


def test_rejects_corrupt_pdf_without_stack_trace(client, people):
    r = upload(client, people["admin"], "broken.pdf", b"%PDF-1.4\n" + b"garbage" * 50)
    assert r.status_code == 422
    assert "Traceback" not in r.text


def test_rejects_empty_file(client, people):
    assert upload(client, people["admin"], "empty.txt", b"").status_code == 400


def test_rejects_oversized_file(client, people, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    r = upload(client, people["admin"], "big.txt", b"a sentence about printers. " * 60_000)
    assert r.status_code == 413
    assert client.get("/api/kb/documents", headers=people["admin"]).json() == []


def test_rejects_binary_masquerading_as_txt(client, people):
    assert upload(client, people["admin"], "data.txt", b"\x00\x01\x02" * 100).status_code == 422


def test_duplicate_upload_rejected(client, people):
    assert upload(client, people["admin"], "a.txt", PASSWORD_TXT).status_code == 201
    r = upload(client, people["admin"], "renamed.txt", PASSWORD_TXT)
    assert r.status_code == 409 and "already uploaded" in r.json()["detail"]


def test_path_traversal_filename_is_neutralised(client, people, db, tmp_path):
    r = upload(client, people["admin"], "../../../etc/evil.txt", PASSWORD_TXT)
    assert r.status_code == 201
    assert r.json()["filename"] == "evil.txt"
    stored = db.query(KbDocument).one().stored_name
    assert "/" not in stored and "\\" not in stored
    assert (Path(get_settings().uploads_dir) / stored).is_file()


# ---------- management ----------
def test_delete_removes_document_chunks_and_file(client, people, db):
    doc = upload(client, people["admin"], "p.txt", PASSWORD_TXT).json()
    stored = db.query(KbDocument).one().stored_name
    assert client.delete(f"/api/kb/documents/{doc['id']}", headers=people["admin"]).status_code == 204
    assert db.query(KbDocument).count() == 0 and db.query(KbChunk).count() == 0
    assert not (Path(get_settings().uploads_dir) / stored).exists()
    assert client.delete(f"/api/kb/documents/{doc['id']}", headers=people["admin"]).status_code == 404


def test_reindex_rebuilds_chunks_and_fixes_stale_documents(client, people, db):
    doc = upload(client, people["admin"], "p.txt", PASSWORD_TXT).json()
    row = db.query(KbDocument).one()
    row.embedding_model = "some-old-model"  # simulate an embedder change
    db.commit()
    listed = client.get("/api/kb/documents", headers=people["admin"]).json()[0]
    assert listed["stale"] is True
    # Stale documents are invisible to retrieval until re-indexed.
    hits = client.post("/api/kb/search", headers=people["admin"], json={"query": "reset forgotten password"}).json()
    assert hits == []
    assert client.post(f"/api/kb/documents/{doc['id']}/reindex", headers=people["admin"]).status_code == 200
    assert client.get("/api/kb/documents", headers=people["admin"]).json()[0]["stale"] is False
    hits = client.post("/api/kb/search", headers=people["admin"], json={"query": "reset forgotten password"}).json()
    assert hits and hits[0]["document_name"] == "p.txt"


def test_reindex_with_missing_file_fails_cleanly_and_keeps_old_index(client, people, db):
    doc = upload(client, people["admin"], "p.txt", PASSWORD_TXT).json()
    row = db.query(KbDocument).one()
    (Path(get_settings().uploads_dir) / row.stored_name).unlink()
    before = db.query(KbChunk).count()
    assert client.post(f"/api/kb/documents/{doc['id']}/reindex", headers=people["admin"]).status_code == 409
    assert db.query(KbChunk).count() == before


def test_reindex_all_summary(client, people):
    upload(client, people["admin"], "a.txt", PASSWORD_TXT)
    upload(client, people["admin"], "b.txt", STAFF_TXT, audience="staff")
    r = client.post("/api/kb/reindex-all", headers=people["admin"])
    assert r.status_code == 200 and r.json()["reindexed"] == 2 and r.json()["failed"] == []


def test_change_audience(client, people):
    doc = upload(client, people["admin"], "a.txt", PASSWORD_TXT).json()
    r = client.patch(f"/api/kb/documents/{doc['id']}", headers=people["admin"], json={"audience": "staff"})
    assert r.status_code == 200 and r.json()["audience"] == "staff"
    assert client.patch(f"/api/kb/documents/{doc['id']}", headers=people["admin"], json={"audience": "nonsense"}).status_code == 422


# ---------- authorisation ----------
def test_employee_cannot_use_any_kb_endpoint(client, people):
    doc = upload(client, people["admin"], "a.txt", PASSWORD_TXT).json()
    h = people["emp1"]
    assert client.get("/api/kb/status", headers=h).status_code == 403
    assert client.get("/api/kb/documents", headers=h).status_code == 403
    assert client.get(f"/api/kb/documents/{doc['id']}/chunks", headers=h).status_code == 403
    assert client.post("/api/kb/search", headers=h, json={"query": "password"}).status_code == 403
    assert upload(client, h, "x.txt", PASSWORD_TXT).status_code == 403
    assert client.delete(f"/api/kb/documents/{doc['id']}", headers=h).status_code == 403


def test_agent_can_read_but_not_modify(client, people):
    doc = upload(client, people["admin"], "a.txt", PASSWORD_TXT).json()
    h = people["agent1"]
    assert client.get("/api/kb/documents", headers=h).status_code == 200
    assert client.get(f"/api/kb/documents/{doc['id']}/chunks", headers=h).status_code == 200
    assert upload(client, h, "x.txt", STAFF_TXT).status_code == 403
    assert client.delete(f"/api/kb/documents/{doc['id']}", headers=h).status_code == 403
    assert client.post(f"/api/kb/documents/{doc['id']}/reindex", headers=h).status_code == 403
    assert client.patch(f"/api/kb/documents/{doc['id']}", headers=h, json={"audience": "staff"}).status_code == 403


def test_unauthenticated_requests_rejected(client, people):
    assert client.get("/api/kb/documents").status_code == 401
    assert client.post("/api/chat/ask", json={"message": "hi there"}).status_code == 401
    assert upload(client, {}, "x.txt", PASSWORD_TXT).status_code == 401


def test_search_endpoint_respects_audience(client, people):
    upload(client, people["admin"], "oncall.txt", STAFF_TXT, audience="staff")
    hits = client.post("/api/kb/search", headers=people["agent1"], json={"query": "page the on-call engineer critical outage"}).json()
    assert hits and hits[0]["document_name"] == "oncall.txt" and hits[0]["audience"] == "staff"


def test_search_validates_input(client, people):
    assert client.post("/api/kb/search", headers=people["admin"], json={"query": ""}).status_code == 422
    assert client.post("/api/kb/search", headers=people["admin"], json={"query": "x", "top_k": 99}).status_code == 422
