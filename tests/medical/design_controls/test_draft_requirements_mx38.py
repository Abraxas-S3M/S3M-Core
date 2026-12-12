"""MX-38 draft_requirements script behaviour on synthetic fixtures."""

from __future__ import annotations

from pathlib import Path

import yaml

from src.medical.design_controls.requirements import (
    draft_requirements_for_module,
    validate_requirements_document,
)

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_IU = _REPO / "fixtures" / "medical" / "design_controls" / "intended_use_pgx.yaml"


def test_validate_requirements_rejects_empty_verification(tmp_path: Path) -> None:
    doc = {
        "module": "pgx",
        "status": "draft",
        "requirements": [
            {
                "id": "REQ-PGX-999",
                "statement": "Test",
                "source": "regulation",
                "verification": [],
            }
        ],
    }
    errors = validate_requirements_document(doc)
    assert any("verification" in e for e in errors)


def test_draft_requirements_includes_prohibited_actions(monkeypatch) -> None:
    from src.medical.design_controls import requirements as req_mod

    sample = yaml.safe_load(_FIXTURE_IU.read_text(encoding="utf-8"))

    def _fake_load(module: str):
        assert module == "pgx"
        return sample

    monkeypatch.setattr(req_mod, "load_intended_use", _fake_load)
    doc = draft_requirements_for_module(
        "pgx",
        test_node_ids=["tests/medical/pgx/test_pgx_smoke.py::test_smoke"],
    )
    assert doc["module"] == "pgx"
    statements = " ".join(r["statement"] for r in doc["requirements"])
    assert "SHALL NOT" in statements
    assert all(r["verification"] for r in doc["requirements"])
