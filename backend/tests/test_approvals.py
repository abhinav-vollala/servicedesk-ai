"""Admin approvals: escalation to Critical and reassignment of an already-assigned ticket."""
from datetime import timedelta

from app.models import Approval, WorkflowEvent, WorkflowRun, utcnow
from app.workflow import service
from tests.wf_helpers import add_rule, fresh, make_ticket, uid


def pending(client, admin):
    return client.get("/api/workflow/approvals?status=pending", headers=admin).json()


def decide(client, admin, approval_id, action="approve", **body):
    return client.post(f"/api/workflow/approvals/{approval_id}/{action}", headers=admin, json=body or ({"reason": "no thanks"} if action == "reject" else {}))


def critical_waiting(client, people, db):
    """A High ticket (priority never set by a person) that breached: raising it to Critical needs an admin."""
    t = make_ticket(client, people["emp1"])
    tk = fresh(db, t["id"])
    tk.priority, tk.priority_source = "High", "automation"
    from app.workflow import sla

    sla.recompute_due(db, tk)
    db.commit()
    now = fresh(db, t["id"]).sla_due_at + timedelta(minutes=1)
    assert service.run_tick(db, now=now)["breaches"] == 1
    (approval,) = pending(client, people["admin"])
    return t["id"], approval, now


def reassign_waiting(client, people, db):
    """Ticket assigned BY AUTOMATION to agent1; a new rule now prefers agent2, so a re-run asks to reassign."""
    add_rule(client, people["admin"], "routing", "pool", {}, {"assign": "least_loaded"}, position=100)
    t = make_ticket(client, people["emp1"])
    assert t["assignee"]["email"] == "agent1@t.com"
    add_rule(client, people["admin"], "routing", "prefer agent2", {}, {"assign": "agent", "agent_id": uid(db, "agent2@t.com")}, position=1)
    run = client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["admin"])
    assert run.status_code == 201
    (approval,) = pending(client, people["admin"])
    return t["id"], approval


# ---------------------------------------------------------------- escalation to Critical
def test_escalation_to_critical_waits_for_an_admin_and_changes_nothing_meanwhile(client, people, db):
    tid, approval, _ = critical_waiting(client, people, db)
    assert approval["action"] == "escalate_critical" and "Critical" in approval["summary"] and approval["status"] == "pending"
    got = fresh(db, tid)
    assert got.priority == "High" and got.escalated is False and got.escalation_level == 0
    assert got.sla_breached_at is not None  # the breach itself is a fact and is recorded
    run = db.query(WorkflowRun).filter_by(workflow="sla_breach").one()
    assert run.status == "awaiting_approval"


def test_approving_applies_exactly_what_was_requested_and_finishes_the_run(client, people, db):
    tid, approval, _ = critical_waiting(client, people, db)
    r = decide(client, people["admin"], approval["id"], reason="go ahead")
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["decided_by"]["email"] == "admin@t.com"
    assert "High -> Critical" in r.json()["result"]
    got = fresh(db, tid)
    assert got.priority == "Critical" and got.escalated is True and got.escalation_level == 1
    assert db.query(WorkflowRun).filter_by(workflow="sla_breach").one().status == "succeeded"


def test_rejecting_applies_nothing_and_cancels_the_run(client, people, db):
    tid, approval, now = critical_waiting(client, people, db)
    r = decide(client, people["admin"], approval["id"], "reject", reason="Let the agent handle it")
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["reason"] == "Let the agent handle it"
    got = fresh(db, tid)
    assert got.priority == "High" and got.escalated is False
    assert db.query(WorkflowRun).filter_by(workflow="sla_breach").one().status == "cancelled"
    assert service.run_tick(db, now=now + timedelta(minutes=5))["breaches"] == 0  # the same level is not re-requested


def test_a_decision_can_only_be_made_once(client, people, db):
    _, approval, _ = critical_waiting(client, people, db)
    assert decide(client, people["admin"], approval["id"]).status_code == 200
    assert decide(client, people["admin"], approval["id"]).status_code == 409
    assert decide(client, people["admin"], approval["id"], "reject").status_code == 409
    assert db.query(WorkflowEvent).filter_by(step="approval_decided").count() == 1


def test_a_rejected_approval_cannot_be_approved_afterwards(client, people, db):
    tid, approval, _ = critical_waiting(client, people, db)
    assert decide(client, people["admin"], approval["id"], "reject").status_code == 200
    assert decide(client, people["admin"], approval["id"]).status_code == 409
    assert fresh(db, tid).priority == "High"


def test_reject_needs_a_reason(client, people, db):
    _, approval, _ = critical_waiting(client, people, db)
    assert client.post(f"/api/workflow/approvals/{approval['id']}/reject", headers=people["admin"], json={}).status_code == 422


def test_if_a_person_changed_the_priority_meanwhile_the_approval_is_not_applied(client, people, db):
    tid, approval, _ = critical_waiting(client, people, db)
    client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"priority": "Low"})  # a human decision, made later
    r = decide(client, people["admin"], approval["id"])
    assert r.status_code == 200 and "Not applied" in r.json()["result"]
    got = fresh(db, tid)
    assert got.priority == "Low" and got.priority_source == "human"


def test_if_the_ticket_was_resolved_meanwhile_the_approval_is_not_applied(client, people, db):
    tid, approval, _ = critical_waiting(client, people, db)
    client.patch(f"/api/tickets/{tid}", headers=people["agent1"], json={"status": "resolved"})
    r = decide(client, people["admin"], approval["id"])
    assert "Not applied" in r.json()["result"] and fresh(db, tid).priority == "High"


def test_unanswered_approvals_expire_and_nothing_is_applied(client, people, db):
    tid, approval, now = critical_waiting(client, people, db)
    assert service.run_tick(db, now=now + timedelta(hours=47))["expired"] == 0
    assert service.run_tick(db, now=now + timedelta(hours=49))["expired"] == 1
    assert service.run_tick(db, now=now + timedelta(hours=50))["expired"] == 0
    got = client.get("/api/workflow/approvals", headers=people["admin"]).json()[0]
    assert got["status"] == "expired" and fresh(db, tid).priority == "High"
    assert decide(client, people["admin"], approval["id"]).status_code == 409
    assert db.query(WorkflowRun).filter_by(workflow="sla_breach").one().status == "cancelled"


def test_an_expired_but_unswept_approval_cannot_be_approved(client, people, db):
    _, approval, _ = critical_waiting(client, people, db)
    row = db.get(Approval, approval["id"])
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert decide(client, people["admin"], approval["id"]).status_code == 409


def test_a_decision_made_just_before_a_crash_is_finished_by_the_next_tick(client, people, db, monkeypatch):
    """The approval was recorded but the server stopped before resuming the run."""
    tid, approval, now = critical_waiting(client, people, db)
    monkeypatch.setattr(service, "resume_run", lambda *a, **k: None)
    assert decide(client, people["admin"], approval["id"]).status_code == 200
    assert fresh(db, tid).priority == "High"          # not applied yet: the resume "crashed"
    monkeypatch.undo()
    assert service.run_tick(db, now=now + timedelta(minutes=1))["resumed"] == 1
    assert fresh(db, tid).priority == "Critical"
    assert service.run_tick(db, now=now + timedelta(minutes=2))["resumed"] == 0


# ---------------------------------------------------------------- reassigning an already-assigned ticket
def test_reassignment_needs_approval_and_is_applied_only_after_it(client, people, db):
    tid, approval = reassign_waiting(client, people, db)
    assert approval["action"] == "reassign" and "agent2" in approval["summary"]
    assert fresh(db, tid).assignee_id == uid(db, "agent1@t.com")        # unchanged while waiting
    assert decide(client, people["admin"], approval["id"]).status_code == 200
    got = fresh(db, tid)
    assert got.assignee_id == uid(db, "agent2@t.com") and got.assignee_source == "automation"


def test_rejected_reassignment_leaves_the_assignee_alone(client, people, db):
    tid, approval = reassign_waiting(client, people, db)
    assert decide(client, people["admin"], approval["id"], "reject").status_code == 200
    assert fresh(db, tid).assignee_id == uid(db, "agent1@t.com")


def test_reassignment_is_refused_if_a_person_took_the_ticket_meanwhile(client, people, db):
    tid, approval = reassign_waiting(client, people, db)
    client.patch(f"/api/tickets/{tid}", headers=people["admin"], json={"assignee_id": uid(db, "agent1@t.com")})  # a human decision
    r = decide(client, people["admin"], approval["id"])
    assert "Not applied" in r.json()["result"]
    got = fresh(db, tid)
    assert got.assignee_id == uid(db, "agent1@t.com") and got.assignee_source == "human"


def test_repeating_the_rerun_does_not_pile_up_approvals_for_the_same_run(client, people, db):
    tid, _ = reassign_waiting(client, people, db)
    assert db.query(Approval).count() == 1
    from app.workflow import engine
    from app.workflow.steps import WORKFLOWS

    run = db.query(WorkflowRun).filter(WorkflowRun.status == "awaiting_approval").one()
    assert engine.claim(db, run, ("awaiting_approval",), utcnow())          # resumed without a decision...
    engine.execute(db, run, WORKFLOWS["intake"])                            # ...asks again, but for the same approval
    assert db.query(Approval).count() == 1


# ---------------------------------------------------------------- who may decide
def test_only_admins_can_see_or_decide_approvals(client, people, db):
    _, approval, _ = critical_waiting(client, people, db)
    for who in ("agent1", "agent2", "emp1"):
        assert client.get("/api/workflow/approvals", headers=people[who]).status_code == 403
        assert decide(client, people[who], approval["id"]).status_code == 403
        assert decide(client, people[who], approval["id"], "reject").status_code == 403
    assert client.get("/api/workflow/approvals").status_code == 401
    assert decide(client, people["admin"], 9999).status_code == 404
    assert fresh(db, db.get(Approval, approval["id"]).ticket_id).priority == "High"


def test_admins_are_notified_when_an_approval_is_needed(client, people, db):
    from app.models import Notification

    critical_waiting(client, people, db)
    kinds = [n.kind for n in db.query(Notification).filter_by(user_id=uid(db, "admin@t.com"))]
    assert "approval_needed" in kinds
    assert db.query(Notification).filter_by(kind="approval_needed").count() == 1
