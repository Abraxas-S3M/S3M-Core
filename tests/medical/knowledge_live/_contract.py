"""Shared JSON-shape checks against recorded fixtures (live API contract)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, Set

import pytest

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "knowledge"


def load_fixture(source_id: str, filename: str) -> Dict[str, Any]:
    import json

    path = _FIXTURE_ROOT / source_id / filename
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return {"_xml": path.read_text(encoding="utf-8")[:256]}


def assert_shape_matches(record: Dict[str, Any], template: Dict[str, Any], *, path: str = "") -> None:
    for key, tmpl_val in template.items():
        if key not in record:
            pytest.fail(f"live response missing field {path}{key}")
        val = record[key]
        if isinstance(tmpl_val, dict) and isinstance(val, dict):
            assert_shape_matches(val, tmpl_val, path=f"{path}{key}.")
        elif isinstance(tmpl_val, list) and isinstance(val, list):
            if tmpl_val and val:
                if isinstance(tmpl_val[0], dict) and isinstance(val[0], dict):
                    assert_shape_matches(val[0], tmpl_val[0], path=f"{path}{key}[0].")


def first_result_keys(source_id: str, fixture_file: str) -> Set[str]:
    doc = load_fixture(source_id, fixture_file)
    if "results" in doc and doc["results"]:
        row = doc["results"][0]
        return set(row.keys()) if isinstance(row, dict) else set()
    if "records" in doc and doc["records"]:
        return set(doc["records"][0].keys())
    return set(doc.keys())
