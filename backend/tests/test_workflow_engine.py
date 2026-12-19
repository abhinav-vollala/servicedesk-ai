"""The engine: duplicate protection, failure containment, retries, crash recovery, concurrency."""
import threading
from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import Base, enable_sqlite_foreign_keys
from app.enums import Role
from app.models import Notification, Ticket, User, WorkflowEvent, WorkflowRun, utcnow
from app.security import hash_password
from app.workflow import engine, service, steps
from app.workflow.engine import Step, StepResult
from tests.wf_helpers import fresh, make_ticket


def runs(db, workflow=None):
    db.expire_all()
    q = db.query(WorkflowRun)
    return q.filter_by(workflow=workflow).all() if workflow else q.all()


def test_creating_a_ticket_runs_the_intake_workflow_and_records_every_step(client, people, db):
    t = make_ticket(client, people["emp1"])
    (run,) = runs(db, "intake")
    assert run.status == "succeeded" and run.ticket_id == t["id"] and run.trigger == "ticket_created"
    events = db.query(WorkflowEvent).filter_by(run_id=run.run_id).order_by(WorkflowEvent.id).all()
    assert [e.step for e in events] == ["classify", "prioritise", "set_sla", "route", "notify"]
    assert all(e.status in ("success", "skipped") and e.duration_ms is not None for e in events)


def test_same_idempotency_key_cannot_start_two_runs(client, people, db):
    t = make_ticket(client, people["emp1"])
    assert engine.start_run(db, "intake", t["id"], "manual", f"intake:{t['id']}") is None  # already used at creation
    assert service.trigger_intake(db, fresh(db, t["id"])) is None
    assert len(runs(db, "intake")) == 1


def test_database_itself_enforces_the_unique_key(db, make_user):
    from sqlalchemy.exc import IntegrityError

    user = make_user("r@t.com")
    ticket = Ticket(requester_id=user.id, title="t", description="d")
    db.add(ticket)
    db.commit()
    for n in range(2):
        db.add(WorkflowRun(run_id=f"id{n}", workflow="intake", ticket_id=ticket.id, idempotency_key="same-key"))
        if n == 0:
            db.commit()
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_a_failing_workflow_never_blocks_ticket_creation_and_is_recorded(client, people, db, monkeypatch):
    def boom(db_, ctx):
        raise RuntimeError("disk on fire")

    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step("classify", boom)])
    r = client.post("/api/tickets", headers=people["emp1"], json={"title": "Printer problem", "description": "It will not print at all"})
    assert r.status_code == 201  # the ticket exists whatever happens to the workflow
    (run,) = runs(db, "intake")
    assert run.status == "failed" and run.attempt == 1 and "disk on fire" in run.error and run.next_retry_at is not None
    failed = db.query(WorkflowEvent).filter_by(run_id=run.run_id, status="failed").one()
    assert failed.step == "classify" and failed.outcome == "Step failed"
    assert db.get(Ticket, r.json()["id"]) is not None


def test_a_step_that_fails_midway_leaves_no_partial_changes(client, people, db, monkeypatch):
    def half_done(db_, ctx):
        ctx.ticket.title = "CHANGED BY A BROKEN STEP"
        ctx.ticket.priority = "Critical"
        raise RuntimeError("fails after mutating")

    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step("prioritise", half_done)])
    t = make_ticket(client, people["emp1"])
    after = fresh(db, t["id"])
    assert after.title != "CHANGED BY A BROKEN STEP" and after.priority == "Medium"


def test_failed_run_is_retried_without_repeating_completed_steps(client, people, db, monkeypatch):
    calls = {"first": 0, "second": 0}

    def first(db_, ctx):
        calls["first"] += 1
        return StepResult("success", "one")

    def second(db_, ctx):
        calls["second"] += 1
        if calls["second"] == 1:
            raise RuntimeError("transient")
        return StepResult("success", "two")

    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step("first", first), Step("second", second)])
    make_ticket(client, people["emp1"])
    (run,) = runs(db, "intake")
    assert run.status == "failed"
    assert service.run_tick(db, now=utcnow() + timedelta(seconds=30))["retried"] == 0  # too early
    assert service.run_tick(db, now=utcnow() + timedelta(seconds=61))["retried"] == 1
    (run,) = runs(db, "intake")
    assert run.status == "succeeded" and run.attempt == 2 and run.error in (None, "")
    assert calls == {"first": 1, "second": 2}  # "first" was NOT redone
    assert service.run_tick(db, now=utcnow() + timedelta(seconds=500))["retried"] == 0


def test_retries_stop_after_max_attempts_and_an_admin_can_recover(client, people, db, monkeypatch):
    state = {"broken": True}

    def flaky(db_, ctx):
        if state["broken"]:
            raise RuntimeError("still broken")
        return StepResult("success", "fixed")

    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step("flaky", flaky)])
    make_ticket(client, people["emp1"])
    base = utcnow()
    for offset in (61, 61 + 121):  # attempts 2 and 3, each after its growing delay
        service.run_tick(db, now=base + timedelta(seconds=offset))
    (run,) = runs(db, "intake")
    assert run.status == "failed" and run.attempt == 3 and run.next_retry_at is None  # out of attempts
    assert service.run_tick(db, now=base + timedelta(days=1))["retried"] == 0
    state["broken"] = False
    r = client.post(f"/api/workflow/runs/{run.run_id}/retry", headers=people["admin"])
    assert r.status_code == 200 and r.json()["status"] == "succeeded" and r.json()["attempt"] == 1
    assert client.post(f"/api/workflow/runs/{run.run_id}/retry", headers=people["admin"]).status_code == 409  # not failed any more


def test_claiming_a_run_is_compare_and_set_so_only_one_caller_wins(client, people, db, monkeypatch):
    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step("x", lambda d, c: (_ for _ in ()).throw(RuntimeError("no")))])
    make_ticket(client, people["emp1"])
    (run,) = runs(db, "intake")
    assert run.status == "failed"
    assert engine.claim(db, run, ("failed",), utcnow(), bump_attempt=True, expect_attempt=1) is True
    assert engine.claim(db, run, ("failed",), utcnow(), bump_attempt=True, expect_attempt=1) is False  # already taken
    assert fresh_run(db, run).attempt == 2


def fresh_run(db, run):
    db.expire_all()
    return db.get(WorkflowRun, run.id)


def test_crashed_run_is_recovered_after_restart_and_skips_finished_steps(client, people, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "automation_enabled", False)
    t = make_ticket(client, people["emp1"])
    monkeypatch.setattr(get_settings(), "automation_enabled", True)
    assert runs(db) == []
    # a run that was "running" when the server died, with its first step already done
    stale = utcnow() - timedelta(minutes=10)
    run = WorkflowRun(run_id="crashed1", workflow="intake", ticket_id=t["id"], idempotency_key=f"intake:{t['id']}",
                      status="running", started_at=stale, heartbeat_at=stale)
    db.add(run)
    db.add(WorkflowEvent(ticket_id=t["id"], run_id="crashed1", step="classify", status="success", outcome="done before the crash"))
    db.commit()
    seen = []
    original = list(steps.WORKFLOWS["intake"])
    monkeypatch.setitem(steps.WORKFLOWS, "intake", [Step(s.name, (lambda fn, n: (lambda d, c: (seen.append(n), fn(d, c))[1]))(s.fn, s.name)) for s in original])
    assert service.run_tick(db)["recovered"] == 1
    done = fresh_run(db, run)
    assert done.status == "succeeded" and done.attempt == 2
    assert "classify" not in seen and seen == ["prioritise", "set_sla", "route", "notify"]
    assert service.run_tick(db)["recovered"] == 0  # idempotent


def test_a_run_that_is_still_alive_is_not_recovered(client, people, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "automation_enabled", False)
    t = make_ticket(client, people["emp1"])
    monkeypatch.setattr(get_settings(), "automation_enabled", True)
    db.add(WorkflowRun(run_id="alive1", workflow="intake", ticket_id=t["id"], idempotency_key=f"intake:{t['id']}", status="running"))
    db.commit()
    assert service.run_tick(db)["recovered"] == 0
    assert fresh_run(db, db.query(WorkflowRun).one()).status == "running"


def test_stalled_run_out_of_attempts_is_marked_failed_not_looped_forever(client, people, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "automation_enabled", False)
    t = make_ticket(client, people["emp1"])
    monkeypatch.setattr(get_settings(), "automation_enabled", True)
    stale = utcnow() - timedelta(minutes=10)
    db.add(WorkflowRun(run_id="old1", workflow="intake", ticket_id=t["id"], idempotency_key=f"intake:{t['id']}",
                       status="running", attempt=3, started_at=stale, heartbeat_at=stale))
    db.commit()
    service.run_tick(db)
    run = db.query(WorkflowRun).one()
    db.refresh(run)
    assert run.status == "failed" and "ran out of attempts" in run.error


def test_automation_can_be_switched_off_and_tickets_still_work(client, people, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "automation_enabled", False)
    t = make_ticket(client, people["emp1"])
    assert runs(db) == [] and fresh(db, t["id"]).sla_due_at is None and service.run_tick(db) == {k: 0 for k in service.run_tick(db)}


def test_rerun_of_intake_is_idempotent_for_a_double_click(client, people, db):
    t = make_ticket(client, people["emp1"])
    first = client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["agent1"])
    assert first.status_code == 201 and first.json()["trigger"] == "manual"
    # the same key again (what a racing second click would compute) is refused by the database
    again = engine.start_run(db, "intake", t["id"], "manual", first.json()["run_id"] and f"intake:{t['id']}:rerun:1")
    assert again is None
    assert len(runs(db, "intake")) == 2  # creation + exactly one re-run


# ---- real concurrency: two schedulers tick at the same moment on a file database
def test_two_schedulers_ticking_at_once_escalate_exactly_once(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'c.db'}", connect_args={"check_same_thread": False, "timeout": 30})
    enable_sqlite_foreign_keys(eng)
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    now = utcnow()
    setup = Session()
    admin = User(email="a@t.com", full_name="Admin", password_hash=hash_password("x" * 8), role=Role.admin.value)
    emp = User(email="e@t.com", full_name="Emp", password_hash=hash_password("x" * 8), role=Role.employee.value)
    setup.add_all([admin, emp])
    setup.commit()
    ticket = Ticket(requester_id=emp.id, title="Printer offline", description="printer offline", status="open", priority="Medium",
                    created_at=now - timedelta(days=2), sla_started_at=now - timedelta(days=2), sla_due_at=now - timedelta(hours=1))
    setup.add(ticket)
    setup.commit()
    tid = ticket.id
    setup.close()

    barrier, results, errors = threading.Barrier(2), [], []

    def worker():
        session = Session()
        try:
            barrier.wait()
            results.append(service.run_tick(session, now=now))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not errors
    check = Session()
    try:
        all_runs = check.query(WorkflowRun).filter(WorkflowRun.workflow == "sla_breach").all()
        assert len(all_runs) == 1 and all_runs[0].status == "succeeded"
        got = check.get(Ticket, tid)
        assert got.escalation_level == 1 and got.priority == "High" and got.escalated is True
        assert check.query(Notification).filter_by(kind="sla_breach").count() == 1  # one admin, once
    finally:
        check.close()
        eng.dispose()
