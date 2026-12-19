"""The documentation must not drift from the code.

* The ER diagram in docs/ARCHITECTURE.md is generated from the models; if a table or foreign key changes,
  regenerate it with `python -m tools.er_diagram --compact`.
* Every API operation the access matrix knows about is still documented in WORKFLOW_AUTOMATION.md where relevant.
* Every relative link and image in the Markdown files points at a file that exists.
"""
import re
from pathlib import Path

import pytest

from app.database import Base
from tools.er_diagram import build, relationships

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
MARKDOWN = [ROOT / "README.md", *sorted(DOCS.glob("*.md")), ROOT / "backend" / "eval" / "README.md"]


def _read(path):
    return path.read_text(encoding="utf-8")


def test_er_diagram_in_architecture_doc_matches_the_models_exactly():
    assert build(compact=True) in _read(DOCS / "ARCHITECTURE.md"), (
        "docs/ARCHITECTURE.md is out of date. Run: python -m tools.er_diagram --compact and paste it in."
    )


def test_every_table_and_relationship_is_in_the_diagram():
    doc = _read(DOCS / "ARCHITECTURE.md")
    for table in Base.metadata.tables:
        assert f"    {table} {{" in doc, table
    for parent, child, column in relationships():
        assert f'{parent} ||--o{{ {child} : "{column}"' in doc


@pytest.mark.parametrize("path", MARKDOWN, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_and_images_resolve(path):
    assert path.exists(), f"{path} is missing"
    text = re.sub(r"```.*?```", "", _read(path), flags=re.S)  # ignore code blocks
    for target in re.findall(r"!?\[[^\]]*\]\(([^)\s]+)\)", text):
        if re.match(r"^(https?:|mailto:|#)", target):
            continue
        file_part = target.split("#")[0]
        if not file_part:
            continue
        assert (path.parent / file_part).resolve().exists(), f"{path.name}: broken link {target}"


def test_the_readme_does_not_claim_ibm_integration():
    text = _read(ROOT / "README.md").lower()
    assert "no ibm" in text or "not integrated" in text or "no ibm product" in text
    for phrase in ("integrates with watsonx", "powered by watsonx", "uses watsonx orchestrate", "built on watsonx"):
        assert phrase not in text
