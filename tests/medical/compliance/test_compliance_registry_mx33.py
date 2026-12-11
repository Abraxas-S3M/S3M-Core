"""MX-33 — intended-use registry coverage and compliance control evidence resolution."""

from __future__ import annotations

from pathlib import Path

import yaml

from src.medical.compliance.loader import (
    load_compliance_controls,
    load_intended_use_registry,
    validate_compliance_controls_document,
    validate_intended_use_registry_document,
)
from src.medical.compliance.modules import list_medx_domain_modules, repo_root

_REPO = repo_root()
_REGISTRY = _REPO / "configs" / "medical" / "intended_use_registry.yaml"
_CONTROLS = _REPO / "configs" / "medical" / "compliance_controls.yaml"


def test_intended_use_registry_schema_valid() -> None:
    doc = load_intended_use_registry(_REGISTRY)
    errors = validate_intended_use_registry_document(doc)
    assert not errors, errors


def test_every_medx_module_has_registry_entry() -> None:
    doc = load_intended_use_registry(_REGISTRY)
    modules = doc.get("modules") or {}
    for name in list_medx_domain_modules():
        assert name in modules, f"missing registry entry for {name}"


def test_compliance_controls_evidence_resolves() -> None:
    doc = load_compliance_controls(_CONTROLS)
    errors = validate_compliance_controls_document(doc, repo=_REPO)
    assert not errors, errors


def test_compliance_controls_yaml_lists_required_frameworks() -> None:
    raw = yaml.safe_load(_CONTROLS.read_text(encoding="utf-8"))
    frameworks = {str(c.get("framework")) for c in raw.get("controls", []) if isinstance(c, dict)}
    required = {
        "HIPAA Security Rule",
        "42 CFR Part 2",
        "info blocking",
        "CMS-0057-F",
        "FDA CDS criteria",
        "DEA telemedicine",
        "DoD SRG IL4/IL5",
        "NIST 800-53/171",
        "CMMC L2",
        "KSA PDPL + transfer regulation",
        "SFDA MDS-G010/G027",
        "NCA ECC/CCC",
        "GDPR",
        "EU AI Act",
        "MDR",
        "EHDS",
        "NIS2",
    }
    missing = sorted(required - frameworks)
    assert not missing, f"missing framework mappings: {missing}"
