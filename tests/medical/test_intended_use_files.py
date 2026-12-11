"""Validate MEDX intended-use YAML files against the MX-03 schema."""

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

    for path in sorted(_DOCS_DIR.glob("*.yaml")):
        if path.name == "_schema.yaml":
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(doc, dict), path.name
        missing = required - set(doc.keys())
        assert not missing, f"{path.name} missing fields: {sorted(missing)}"
        assert doc["status"] in allowed_status, f"{path.name} invalid status"
