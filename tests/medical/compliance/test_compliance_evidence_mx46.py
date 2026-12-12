"""MX-46 — compliance evidence automation (status, OSCAL, packs, gaps, ACR)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from src.medical.compliance.acr import render_acr_draft_markdown
from src.medical.compliance.evidence_pack import build_evidence_pack, refuse_secret_content
from src.medical.compliance.gaps import _ORGANIZATIONAL_HUMAN_ITEMS, iter_gap_controls, render_gaps_markdown
from src.medical.compliance.loader import (
    _CONTROL_ALLOWED_STATUS,
    load_compliance_controls,
    validate_compliance_controls_document,
)
from src.medical.compliance.oscal import build_component_definition, validate_component_definition_minimal

_REPO = Path(__file__).resolve().parents[3]
_CONTROLS = _REPO / "configs" / "medical" / "compliance_controls.yaml"


def test_every_control_has_allowed_status() -> None:
    doc = load_compliance_controls(_CONTROLS)
    for ctrl in doc.get("controls") or []:
        assert ctrl.get("status") in _CONTROL_ALLOWED_STATUS, ctrl.get("id")


def test_compliance_register_includes_mx36_through_mx45_rows() -> None:
    raw = yaml.safe_load(_CONTROLS.read_text(encoding="utf-8"))
    ids = {str(c.get("id")) for c in raw.get("controls", []) if isinstance(c, dict)}
    for required in (
        "MX-36-MED-REC-KNOWLEDGE",
        "MX-40-FIPS-CRYPTO",
        "MX-42-RESIDENCY",
        "MX-44-DATA-LIFECYCLE",
        "MX-45-MODEL-CHANGE-CONTROL",
        "FDA-524B-SBOM",
        "IEC-62304-SDLC",
        "SECTION-508-WCAG22AA",
    ):
        assert required in ids


def test_oscal_component_definition_structure() -> None:
    doc = load_compliance_controls(_CONTROLS)
    component = build_component_definition(doc)
    errors = validate_component_definition_minimal(component)
    assert not errors, errors
    reqs = component["component-definition"]["components"][0]["control-implementations"][0][
        "implemented-requirements"
    ]
    assert len(reqs) >= 40


def test_evidence_pack_refuses_secret_patterns(tmp_path: Path) -> None:
    bad = tmp_path / "secret.txt"
    bad.write_text("leaked sk-live-" + ("a" * 32), encoding="utf-8")
    try:
        refuse_secret_content(bad)
    except ValueError as exc:
        assert "refusing" in str(exc)
    else:
        raise AssertionError("expected secret refusal")


def test_evidence_pack_builds_offline(tmp_path: Path) -> None:
    doc = load_compliance_controls(_CONTROLS)
    result = build_evidence_pack(doc, "hipaa", out_parent=tmp_path, zip_pack=False, repo=_REPO)
    assert result.control_count >= 5
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["framework"] == "hipaa"
    assert manifest["sbom"]


def test_gap_report_lists_organizational_items() -> None:
    doc = load_compliance_controls(_CONTROLS)
    md = render_gaps_markdown(doc)
    assert "ORG-SOC2-TYPE-II" in md
    assert "ORG-PRIVATE-REPO" in md
    org_controls = [c for c in iter_gap_controls(doc) if c.get("status") == "organizational"]
    assert any(c.get("id") == "HIPAA-164-312-a-2-ii" for c in org_controls)
    assert len(_ORGANIZATIONAL_HUMAN_ITEMS) >= 8


def test_acr_draft_references_axe_browser_tests() -> None:
    md = render_acr_draft_markdown()
    assert "DRAFT" in md
    assert "test_medx_i18n_accessibility.py" in md


def test_risk_register_resolves_as_evidence() -> None:
    doc = load_compliance_controls(_CONTROLS)
    errors = validate_compliance_controls_document(doc, repo=_REPO)
    assert not errors, errors
    risk = _REPO / "docs" / "medical" / "security" / "risk_register.yaml"
    assert risk.is_file()
    entries = yaml.safe_load(risk.read_text(encoding="utf-8")).get("risks") or []
    assert len(entries) >= 5
