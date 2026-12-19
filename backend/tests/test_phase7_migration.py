"""An existing (Phase 6) database upgrades in place. Everything here uses throw-away SQLite databases."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import Column, MetaData, Table, create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.migrations import add_missing_columns
from app.models import Ticket, WorkflowEvent, WorkflowRun
from app.workflow import service

NEW_TICKET_COLUMNS = {"category_source", "priority_source", "assignee_source", "sla_started_at", "sla_due_at", "sla_paused_at",
                      "sla_paused_seconds", "sla_warned_at", "sla_breached_at", "escalation_level"}
NEW_TABLES = {"workflow_runs", "automation_rules", "sla_policies", "approvals", "notifications"}


def phase6_database():
    """Tables exactly as Phase 6 left them: no Phase 7 columns, no Phase 7 tables, with legacy rows."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    from sqlalchemy.pool import StaticPool

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    old = MetaData()
    for name, table in Base.metadata.tables.items():
        if name in NEW_TABLES:
            continue
        Table(name, old, *[
            Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable, server_default=c.server_default)
            for c in table.columns if not (name == "tickets" and c.name in NEW_TICKET_COLUMNS)
        ])
    old.create_all(engine)
    now = datetime.now(timezone.utc).isoformat(sep=" ")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id,email,full_name,department,password_hash,role,is_active,created_at) VALUES "
                          "(1,'e@x.com','Emp','', 'h','employee',1,:n),(2,'a@x.com','Agent','', 'h','agent',1,:n),(3,'ad@x.com','Admin','', 'h','admin',1,:n)"), {"n": now})
        conn.execute(text("INSERT INTO tickets (id,ticket_number,requester_id,assignee_id,title,description,category,priority,status,escalated,created_at,updated_at) VALUES "
                          "(1,'TKT-0001',1,2,'Old open ticket','printer offline','Hardware','High','open',0,:old,:old),"
                          "(2,'TKT-0002',1,NULL,'Old resolved ticket','vpn drops','Network','Low','resolved',0,:old,:old)"), {"old": (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(sep=" ")})
        conn.execute(text("INSERT INTO workflow_events (ticket_id,step,status,outcome,detail,provider,created_at) VALUES (1,'ticket_created','success','Ticket opened','','local',:n)"), {"n": now})
    return engine


def upgrade(engine):
    Base.metadata.create_all(engine)       # what startup does: creates the NEW tables
    return add_missing_columns(engine)     # ...then adds the new columns to existing tables


def test_phase6_database_gains_the_new_columns_and_tables_without_losing_rows():
    engine = phase6_database()
    assert not NEW_TICKET_COLUMNS & {c["name"] for c in inspect(engine).get_columns("tickets")}
    added = upgrade(engine)
    assert {f"tickets.{c}" for c in NEW_TICKET_COLUMNS} <= set(added)
    assert NEW_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from tickets")).scalar() == 2
        assert conn.execute(text("select count(*) from workflow_events")).scalar() == 1   # old audit rows intact
    assert upgrade(engine) == []  # idempotent: a second start changes nothing


def test_legacy_tickets_are_protected_and_untracked_after_the_upgrade():
    engine = phase6_database()
    upgrade(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    for ticket in db.query(Ticket):
        assert (ticket.category_source, ticket.priority_source, ticket.assignee_source) == ("human", "human", "human")
        assert ticket.sla_due_at is None and ticket.escalation_level == 0 and ticket.sla_paused_seconds == 0
    # the scheduler must not mass-escalate 40-day-old tickets that were never SLA-tracked
    stats = service.run_tick(db, now=datetime.now(timezone.utc) + timedelta(days=10))
    assert stats["breaches"] == 0 and stats["warnings"] == 0 and db.query(WorkflowRun).count() == 0
    db.close()


def test_rerunning_intake_on_a_legacy_ticket_starts_the_clock_but_changes_nothing_a_person_set():
    from app.models import User

    engine = phase6_database()
    upgrade(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    admin = db.get(User, 3)
    ticket = db.get(Ticket, 1)
    run = service.rerun_intake(db, ticket, admin)
    db.refresh(ticket)
    assert run.status == "succeeded"
    assert (ticket.category, ticket.priority, ticket.assignee_id) == ("Hardware", "High", 2)  # untouched
    assert ticket.sla_due_at is not None                                                       # now tracked
    db.close()


def test_new_columns_do_not_break_creating_new_tickets_on_an_upgraded_database():
    engine = phase6_database()
    upgrade(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    ticket = Ticket(requester_id=1, title="Brand new", description="a new ticket after the upgrade")
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    assert (ticket.category_source, ticket.priority_source, ticket.assignee_source) == ("default", "default", "default")  # new rows are NOT locked
    db.close()
