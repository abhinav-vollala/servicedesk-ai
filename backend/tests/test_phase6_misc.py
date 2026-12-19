from sqlalchemy import create_engine, inspect, text

from app.migrations import add_missing_columns
from app.models import Ticket
from app.seed import HISTORY_TICKETS, seed, seed_history


def test_seed_history_is_opt_in_and_idempotent(db):
    seed(db, "Passw0rd!", demo_tickets=True)
    assert db.query(Ticket).count() == 6  # the existing demo set is unchanged
    assert seed_history(db) == len(HISTORY_TICKETS)
    assert seed_history(db) == 0
    assert db.query(Ticket).filter(Ticket.resolution_note.isnot(None)).count() >= 4


def test_migration_adds_phase6_columns_to_a_phase5_database():
    """Create the tables exactly as Phase 5 left them (no Phase 6 columns), then upgrade in place."""
    from sqlalchemy import Column, MetaData, Table
    from app.database import Base

    engine = create_engine("sqlite://")
    old = MetaData()
    new_columns = {"resolution_note", "kind", "edited_text", "rejection_reason", "regenerated_from",
                   "published_comment_id", "confidence", "created_by", "generator"}
    for name in ("tickets", "ai_suggestions", "users"):
        source = Base.metadata.tables[name]
        Table(name, old, *[
            Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable, server_default=c.server_default)
            for c in source.columns if c.name not in new_columns
        ])
    old.create_all(engine)
    added = add_missing_columns(engine)
    assert "tickets.resolution_note" in added
    assert {"ai_suggestions.kind", "ai_suggestions.edited_text", "ai_suggestions.published_comment_id"} <= set(added)
    cols = {c["name"] for c in inspect(engine).get_columns("ai_suggestions")}
    assert {"kind", "rejection_reason", "regenerated_from", "confidence", "created_by", "generator"} <= cols
    assert add_missing_columns(engine) == []  # idempotent
