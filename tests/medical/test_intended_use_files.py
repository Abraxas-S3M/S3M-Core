"""Validate MEDX intended-use YAML files against the MX-03 / MX-37 schema."""

from __future__ import annotations

from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[2]
_SCHEMA_PATH = _REPO / "docs" / "medical" / "intended_use" / "_schema.yaml"
_DOCS_DIR = _REPO / "docs" / "medical" / "intended_use"


def test_intended_use_documents_match_schema() -> None:
    schema = yaml.safe_load(_SCHEMA_PATH.read_text(encoding="utf-8"))
    required = set(schema["required_fields"])
    allowed_status = set(schema["allowed_status"])
    allowed_rc = set(schema["allowed_regulatory_class"])
    allowed_aud = set(schema["allowed_audience"])
    cds_keys = set(schema["fda_cds_criteria_keys"])

    for path in sorted(_DOCS_DIR.glob("*.yaml")):
        if path.name == "_schema.yaml":
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(doc, dict), path.name
        missing = required - set(doc.keys())
        assert not missing, f"{path.name} missing fields: {sorted(missing)}"
        assert doc["status"] in allowed_status, f"{path.name} invalid status"
        assert doc["regulatory_class"] in allowed_rc, f"{path.name} invalid regulatory_class"
        assert doc["audience"] in allowed_aud, f"{path.name} invalid audience"
        assert isinstance(doc["patient_release_requires_clinician_approval"], bool), path.name
        assert doc.get("review_note"), f"{path.name} needs review_note"
        if doc["regulatory_class"] == "non_device_cds":
            block = doc.get("fda_cds_criteria") or {}
            assert set(block.keys()) == cds_keys, f"{path.name} fda_cds_criteria incomplete"
            for key in cds_keys:
                entry = block[key]
                assert isinstance(entry, dict) and "met" in entry and "evidence" in entry, path.name
