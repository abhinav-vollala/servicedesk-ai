"""Print a Mermaid ER diagram generated from the SQLAlchemy models, so the docs cannot drift from the code.

    python -m tools.er_diagram            # prints the diagram
    python -m tools.er_diagram --compact  # only primary/foreign keys and a few key columns (for the README)

tests/test_docs.py fails if docs/ARCHITECTURE.md lacks a table or a relationship that exists in the models.
"""
import sys

from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.database import Base


def _type(col) -> str:
    name = col.type.__class__.__name__.lower()
    return {"string": "string", "integer": "int", "boolean": "bool", "datetime": "datetime", "text": "text",
            "float": "float", "largebinary": "blob", "json": "json"}.get(name, name)


def relationships() -> list[tuple[str, str, str]]:
    """(parent table, child table, foreign-key column) for every foreign key."""
    out = []
    for table in Base.metadata.sorted_tables:
        for fk in table.foreign_keys:
            out.append((fk.column.table.name, table.name, fk.parent.name))
    return sorted(out)


def build(compact: bool = False) -> str:
    lines = ["erDiagram"]
    for parent, child, column in relationships():
        lines.append(f'    {parent} ||--o{{ {child} : "{column}"')
    for table in Base.metadata.sorted_tables:
        lines.append(f"    {table.name} {{")
        fks = {fk.parent.name for fk in table.foreign_keys}
        for col in table.columns:
            keys = []
            if col.primary_key:
                keys.append("PK")
            if col.name in fks:
                keys.append("FK")
            if col.unique or any(getattr(c, "unique", False) and col.name in c.columns for c in table.constraints):
                keys.append("UK")
            if compact and not keys and col.name not in {"status", "title", "email", "role", "priority", "name"}:
                continue
            lines.append(f"        {_type(col)} {col.name}{' ' + ','.join(keys) if keys else ''}")
        lines.append("    }")
    return "\n".join(lines)


if __name__ == "__main__":
    print(build(compact="--compact" in sys.argv))
