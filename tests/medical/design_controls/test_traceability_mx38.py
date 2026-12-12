"""MX-38 traceability validation failure and success cases."""

from __future__ import annotations

from pathlib import Path

import yaml

from src.medical.design_controls.traceability import validate_traceability

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "design_controls"


def _load(name: str) -> dict:
    return yaml.safe_load((_FIXTURE_ROOT / name).read_text(encoding="utf-8"))


def test_traceability_fails_when_requirement_has_no_verification() -> None:
    requirements = {"pgx": _load("requirements_missing_verification.yaml")}
    hazards = _load("hazards_mini.yaml")
    safety = _load("safety_classes_mini.yaml")
    errors = validate_traceability(
        requirements=requirements,
        hazards_doc=hazards,
        safety_doc=safety,
        known_nodes=frozenset({"tests/medical/pgx/test_pgx_smoke.py::test_smoke"}),
    )
    assert any("no verification" in e.lower() or "verification" in e for e in errors)


def test_traceability_fails_when_hazard_control_unknown() -> None:
    requirements = {"pgx": _load("requirements_mini.yaml")}
    hazards = _load("hazards_bad_control.yaml")
    safety = _load("safety_classes_mini.yaml")
    errors = validate_traceability(
        requirements=requirements,
        hazards_doc=hazards,
        safety_doc=safety,
        known_nodes=frozenset({"tests/medical/pgx/test_pgx_smoke.py::test_smoke"}),
    )
    assert any("risk_control" in e for e in errors)


def test_traceability_passes_mini_registry() -> None:
    requirements = {"pgx": _load("requirements_mini.yaml")}
    hazards = _load("hazards_mini.yaml")
    safety = _load("safety_classes_mini.yaml")
    errors = validate_traceability(
        requirements=requirements,
        hazards_doc=hazards,
        safety_doc=safety,
        known_nodes=frozenset({"tests/medical/pgx/test_pgx_smoke.py::test_smoke"}),
    )
    assert errors == []
