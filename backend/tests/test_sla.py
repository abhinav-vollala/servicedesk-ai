"""SLA clock: exact pause/resume, warnings, escalation levels, protection of human decisions, restart safety."""
from datetime import timedelta

from app.models import Notification, WorkflowRun, utcnow
from app.workflow import service, sla
from tests.wf_helpers import fresh, make_ticket, uid

H = timedelta(hours=1)


def ticket_with_sla(client, people, db, **kw):
    t = make_ticket(client, people["emp1"], **kw)
    return fresh(db, t["id"])


def assign_by_human(client, people, db, ticket_id, who="agent1", email="agent1@t.com"):
    r = client.patch(f"/api/tickets/{ticket_id}", headers=people[who], json={"assignee_id": uid(db, email)})
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------- the window
def test_intake_starts_the_clock_from_the_default_policy(client, people, db):
    t = ticket_with_sla(client, people, db)
    assert t.priority == "Medium" and t.sla_started_at == t.created_at
    assert t.sla_due_at == t.created_at + 24 * H  # demo default: Medium = 24 h


def test_human_priority_change_recomputes_the_due_time(client, people, db):
    t = ticket_with_sla(client, people, db)
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"priority": "High"})
    assert fresh(db, t.id).sla_due_at == t.created_at + 8 * H


def test_policy_hours_are_editable_and_validated(client, people, db):
    ok = client.put("/api/automation/sla", headers=people["admin"], json={"hours": {"Critical": 2, "High": 6, "Medium": 12, "Low": 48}})
    assert ok.status_code == 200 and ok.json()["customised"] is True and ok.json()["hours"]["Medium"] == 12
    t = ticket_with_sla(client, people, db)
    assert t.sla_due_at == t.created_at + 12 * H
    bad = client.put("/api/automation/sla", headers=people["admin"], json={"hours": {"Critical": 10, "High": 6, "Medium": 12, "Low": 48}})
    assert bad.status_code == 422  # Critical may not be slower than High
    assert client.put("/api/automation/sla", headers=people["admin"], json={"hours": {"Critical": 0, "High": 6, "Medium": 12, "Low": 48}}).status_code == 422
    assert client.put("/api/automation/sla", headers=people["admin"], json={"hours": {"Critical": 1, "High": 6}}).status_code == 422


# ---------------------------------------------------------------- pause and resume (exact)
def test_waiting_pauses_the_clock_and_resumes_with_exactly_the_remaining_time(client, people, db):
    t = ticket_with_sla(client, people, db)
    due0, start = t.sla_due_at, t.sla_started_at
    paused_at = start + 10 * H
    sla.on_status_change(db, t, "open", "waiting", paused_at)
    t.status = "waiting"
    assert t.sla_paused_at == paused_at
    remaining_when_paused = due0 - paused_at  # 14 h left
    resumed_at = paused_at + 5 * H
    sla.on_status_change(db, t, "waiting", "in_progress", resumed_at)
    t.status = "in_progress"
    assert t.sla_paused_at is None and t.sla_paused_seconds == 5 * 3600
    assert t.sla_due_at == due0 + 5 * H
    assert t.sla_due_at - resumed_at == remaining_when_paused  # the SAME time is left as when it stopped


def test_several_pauses_accumulate(client, people, db):
    t = ticket_with_sla(client, people, db)
    due0, s = t.sla_due_at, t.sla_started_at
    for start_h, length_h in ((1, 2), (6, 3), (20, 1)):
        sla.on_status_change(db, t, "open", "waiting", s + start_h * H)
        sla.on_status_change(db, t, "waiting", "open", s + (start_h + length_h) * H)
    assert t.sla_paused_seconds == 6 * 3600 and t.sla_due_at == due0 + 6 * H


def test_paused_state_is_reported_frozen(client, people, db):
    t = ticket_with_sla(client, people, db)
    sla.on_status_change(db, t, "open", "waiting", t.sla_started_at + 10 * H)
    t.status = "waiting"
    s1 = sla.sla_state(t, t.sla_started_at + 11 * H)
    s2 = sla.sla_state(t, t.sla_started_at + 90 * H)
    assert s1["state"] == s2["state"] == "paused" and s1["remaining_seconds"] == s2["remaining_seconds"] == 14 * 3600


def test_status_changes_through_the_api_pause_and_resume(client, people, db):
    t = ticket_with_sla(client, people, db)
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"status": "waiting"})
    waiting = fresh(db, t.id)
    assert waiting.sla_paused_at is not None
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"status": "in_progress"})
    after = fresh(db, t.id)
    assert after.sla_paused_at is None and after.sla_due_at >= t.sla_due_at and after.sla_paused_seconds >= 0


def test_waiting_tickets_never_breach_however_late(client, people, db):
    t = ticket_with_sla(client, people, db)
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"status": "waiting"})
    stats = service.run_tick(db, now=t.created_at + timedelta(days=30))
    assert stats["breaches"] == 0 and stats["warnings"] == 0
    assert fresh(db, t.id).escalation_level == 0


def test_resolved_and_closed_tickets_do_not_breach(client, people, db):
    a, b = ticket_with_sla(client, people, db), ticket_with_sla(client, people, db)
    client.patch(f"/api/tickets/{a.id}", headers=people["agent1"], json={"status": "resolved"})
    client.patch(f"/api/tickets/{b.id}", headers=people["agent1"], json={"status": "closed"})
    assert service.run_tick(db, now=a.created_at + timedelta(days=30))["breaches"] == 0
    assert sla.sla_state(fresh(db, a.id), utcnow())["state"] == "met"


# ---------------------------------------------------------------- warnings
def test_warning_at_75_percent_once_to_the_assignee(client, people, db):
    t = ticket_with_sla(client, people, db)
    assign_by_human(client, people, db, t.id)
    before = t.created_at + 17 * H
    assert service.run_tick(db, now=before)["warnings"] == 0  # 17 of 24 hours: not yet
    at = t.created_at + 19 * H
    assert service.run_tick(db, now=at)["warnings"] == 1
    assert service.run_tick(db, now=at + 60 * timedelta(seconds=1))["warnings"] == 0  # once only
    got = db.query(Notification).filter_by(kind="sla_warning").all()
    assert [n.user_id for n in got] == [uid(db, "agent1@t.com")]
    assert sla.sla_state(fresh(db, t.id), at)["state"] == "at_risk"


def test_unassigned_warning_goes_to_admins(client, people, db):
    t = ticket_with_sla(client, people, db)
    service.run_tick(db, now=t.created_at + 20 * H)
    assert [n.user_id for n in db.query(Notification).filter_by(kind="sla_warning").all()] == [uid(db, "admin@t.com")]


# ---------------------------------------------------------------- breach and escalation levels
def test_breach_escalates_one_level_once_and_restarts_the_window(client, people, db):
    t = ticket_with_sla(client, people, db)
    assign_by_human(client, people, db, t.id)
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"category": "Hardware"})  # unrelated human edit
    due = fresh(db, t.id).sla_due_at
    now = due + timedelta(minutes=1)
    assert service.run_tick(db, now=now)["breaches"] == 1
    got = fresh(db, t.id)
    # priority was never set by a person (the default), so automation may raise it: Medium -> High
    assert got.priority == "High" and got.escalated is True and got.escalation_level == 1
    assert got.sla_breached_at is not None and got.sla_started_at == now and got.sla_due_at == now + 8 * H
    assert service.run_tick(db, now=now)["breaches"] == 0  # same tick again: nothing repeats
    assert service.run_tick(db, now=now + timedelta(minutes=5))["breaches"] == 0
    assert db.query(WorkflowRun).filter_by(workflow="sla_breach").count() == 1
    # the assignee and the admin are told, each once
    kinds = sorted((n.user_id, n.kind) for n in db.query(Notification).filter_by(kind="sla_breach"))
    assert kinds == sorted([(uid(db, "agent1@t.com"), "sla_breach"), (uid(db, "admin@t.com"), "sla_breach")])


def test_a_human_set_priority_is_never_changed_by_escalation(client, people, db):
    t = ticket_with_sla(client, people, db)
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"priority": "Low"})
    due = fresh(db, t.id).sla_due_at
    assert service.run_tick(db, now=due + timedelta(minutes=1))["breaches"] == 1
    got = fresh(db, t.id)
    assert got.priority == "Low" and got.priority_source == "human"  # protected
    assert got.escalation_level == 1 and got.escalated is True  # the escalation itself still happened


def test_levels_cap_at_three_and_critical_needs_approval(client, people, db):
    t = ticket_with_sla(client, people, db)
    now = fresh(db, t.id).sla_due_at + timedelta(minutes=1)
    service.run_tick(db, now=now)                                   # level 1: Medium -> High (automatic)
    assert fresh(db, t.id).priority == "High"
    now = fresh(db, t.id).sla_due_at + timedelta(minutes=1)
    service.run_tick(db, now=now)                                   # level 2: High -> Critical needs an admin
    got = fresh(db, t.id)
    assert got.priority == "High" and got.escalation_level == 1     # nothing applied while it waits
    run = db.query(WorkflowRun).filter_by(workflow="sla_breach", idempotency_key=f"sla-breach:{t.id}:2").one()
    assert run.status == "awaiting_approval"
    # while waiting, further ticks do not pile up duplicate runs or approvals
    for extra in range(3):
        service.run_tick(db, now=now + timedelta(minutes=extra + 1))
    assert db.query(WorkflowRun).filter_by(workflow="sla_breach").count() == 2
    approval = client.get("/api/workflow/approvals?status=pending", headers=people["admin"]).json()[0]
    assert client.post(f"/api/workflow/approvals/{approval['id']}/approve", headers=people["admin"], json={}).status_code == 200
    got = fresh(db, t.id)
    assert got.priority == "Critical" and got.escalation_level == 2
    now = got.sla_due_at + timedelta(minutes=1)
    service.run_tick(db, now=now)                                   # level 3: already Critical, no approval needed
    got = fresh(db, t.id)
    assert got.priority == "Critical" and got.escalation_level == 3
    assert service.run_tick(db, now=got.sla_due_at + 100 * H)["breaches"] == 0  # capped
    assert db.query(WorkflowRun).filter_by(workflow="sla_breach").count() == 3


def test_ticket_resolved_before_the_tick_is_not_escalated(client, people, db):
    t = ticket_with_sla(client, people, db)
    due = t.sla_due_at
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"status": "resolved"})
    assert service.run_tick(db, now=due + H)["breaches"] == 0
    assert fresh(db, t.id).escalation_level == 0


def test_ticket_that_is_not_overdue_when_the_run_executes_is_skipped(client, people, db):
    """A race: the tick saw it overdue, but by the time the step runs it was resolved. Nothing is applied."""
    from app.workflow import engine

    t = ticket_with_sla(client, people, db)
    client.patch(f"/api/tickets/{t.id}", headers=people["agent1"], json={"status": "resolved"})
    run = engine.start_run(db, "sla_breach", t.id, "scheduler", f"sla-breach:{t.id}:1")
    from app.workflow.steps import WORKFLOWS

    engine.execute(db, run, WORKFLOWS["sla_breach"], t.sla_due_at + H)
    db.refresh(run)
    assert run.status == "cancelled" and fresh(db, t.id).escalation_level == 0 and fresh(db, t.id).priority == "Medium"


# ---------------------------------------------------------------- restart safety
def test_ticks_from_a_second_session_after_a_restart_repeat_nothing(client, people, db):
    from sqlalchemy.orm import sessionmaker

    t = ticket_with_sla(client, people, db)
    now = t.sla_due_at + timedelta(minutes=1)
    assert service.run_tick(db, now=now)["breaches"] == 1
    other = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)()  # "the server restarted"
    assert service.run_tick(other, now=now)["breaches"] == 0
    assert service.run_tick(other, now=now + H)["breaches"] == 0
    assert other.query(WorkflowRun).filter_by(workflow="sla_breach").count() == 1


def test_scheduler_loop_survives_errors_and_stops_cleanly(monkeypatch):
    import time

    from app.workflow import scheduler as sch

    calls = {"n": 0}

    def tick(self):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("first tick explodes")
        return {}

    monkeypatch.setattr(sch.Scheduler, "tick_once", tick)
    s = sch.Scheduler(0.05)
    s.start()
    time.sleep(0.4)
    s.stop()
    assert calls["n"] >= 2  # it kept going after the exception
    n = calls["n"]
    time.sleep(0.2)
    assert calls["n"] == n  # and really stopped


def test_scheduler_is_off_when_automation_or_scheduler_is_disabled(monkeypatch):
    from app.config import get_settings
    from app.workflow.scheduler import make_scheduler

    monkeypatch.setattr(get_settings(), "scheduler_enabled", False)
    assert make_scheduler() is None
    monkeypatch.setattr(get_settings(), "scheduler_enabled", True)
    monkeypatch.setattr(get_settings(), "automation_enabled", False)
    assert make_scheduler() is None
    monkeypatch.setattr(get_settings(), "automation_enabled", True)
    assert make_scheduler().interval == 60  # the agreed 60 seconds
