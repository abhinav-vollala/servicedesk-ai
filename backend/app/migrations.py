"""A tiny "add missing columns" helper.

`Base.metadata.create_all` creates missing *tables* but never alters existing ones. When a phase
adds columns to a table that already exists in someone's dev database, this adds them.

Scope is deliberately small: only nullable columns or columns with a server default can be
added (SQLite's ALTER TABLE rule). A production system would use Alembic migrations instead.
"""
import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.database import Base

logger = logging.getLogger("servicedesk.migrations")


def add_missing_columns(engine: Engine) -> list[str]:
    added: list[str] = []
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue  # create_all will build it from scratch
            present = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                if not column.nullable and column.server_default is None:
                    raise RuntimeError(
                        f"Cannot auto-add NOT NULL column {table.name}.{column.name} without a "
                        "server default. Delete the dev database or write a migration."
                    )
                ddl = f'ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(engine.dialect)}'
                if column.server_default is not None:
                    ddl += f" DEFAULT {column.server_default.arg!r}"
                conn.execute(text(ddl))
                added.append(f"{table.name}.{column.name}")
    if added:
        logger.info("Added missing columns: %s", ", ".join(added))
    return added
