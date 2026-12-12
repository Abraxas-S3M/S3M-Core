"""Offline pack manifest — operator bulk dir is gitignored at data/medical/knowledge_bulk/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_MANIFEST = _REPO / "fixtures" / "medical" / "terminology" / "offline_packs" / "manifest.json"
_BULK_ROOT = _REPO / "data" / "medical" / "knowledge_bulk"


def load_manifest() -> Dict[str, Any]:
    return json.loads(_FIXTURE_MANIFEST.read_text(encoding="utf-8"))


def operator_manifest_path() -> Path:
    return _BULK_ROOT / "manifest.sha256.json"


def merged_pack_versions() -> Dict[str, str]:
    versions: Dict[str, str] = {}
    fixture = load_manifest()
    for entry in fixture.get("packs") or []:
        if isinstance(entry, dict):
            versions[str(entry.get("source_id"))] = str(entry.get("version") or "fixture")
    op_path = operator_manifest_path()
    if op_path.is_file():
        op_doc = json.loads(op_path.read_text(encoding="utf-8"))
        for entry in op_doc.get("packs") or []:
            if isinstance(entry, dict):
                versions[str(entry.get("source_id"))] = str(entry.get("version") or "operator")
    return versions


def staleness_for_source(source_id: str, *, live_egress: bool, connector_present: bool) -> Dict[str, Any]:
    versions = merged_pack_versions()
    pack_version = versions.get(source_id)
    if live_egress and connector_present:
        return {
            "stale": False,
            "reason": "live_egress",
            "pack_version": pack_version,
            "fixture_only": False,
        }
    if pack_version:
        return {
            "stale": True,
            "reason": "offline_fixture_slice",
            "pack_version": pack_version,
            "fixture_only": True,
        }
    return {
        "stale": True,
        "reason": "no_pack_loaded",
        "pack_version": None,
        "fixture_only": True,
    }
