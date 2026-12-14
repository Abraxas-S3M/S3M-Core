"""HTTP-facing compliance evidence aggregation (MX-55) — wraps MX-46 loaders."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.compliance.evidence_pack import build_evidence_pack, file_sha256, select_controls
from src.medical.compliance.loader import load_compliance_controls
from src.medical.compliance.modules import repo_root
from src.medical.compliance.evidence import resolve_evidence_pointer

_CONTROL_STATUS_API = {
    "implemented": "collected",
    "partial": "in_progress",
    "planned": "missing",
    "organizational": "not_applicable",
}

_PACKS_ROOT = Path("data/medical/compliance/packs")
_INDEX_NAME = "pack_index.json"


def _packs_dir() -> Path:
    override = (os.environ.get("S3M_MEDX_COMPLIANCE_PACKS_DIR") or "").strip()
    root = Path(override) if override else _PACKS_ROOT
    root.mkdir(parents=True, exist_ok=True)
    return root


def _index_path() -> Path:
    return _packs_dir() / _INDEX_NAME


def _load_index() -> List[Dict[str, Any]]:
    path = _index_path()
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _save_index(rows: List[Dict[str, Any]]) -> None:
    _index_path().write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def _normalize_framework_key(framework: str) -> str:
    key = framework.strip().lower()
    aliases = {"hipaa": "hipaa", "iec 62304": "rmf", "iso 14971": "rmf", "pdpl": "hitrust"}
    return aliases.get(key, key)


def _evidence_items(ctrl: Dict[str, Any], repo: Path) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    for pointer in ctrl.get("evidence") or []:
        if not isinstance(pointer, dict):
            continue
        resolution = resolve_evidence_pointer(repo, pointer)
        if not resolution.ok:
            continue
        ref = str(pointer.get("ref") or pointer.get("path") or "")
        target = (repo / ref).resolve()
        if not target.is_file():
            continue
        items.append({"path": ref, "sha256": file_sha256(target)})
    return items


def list_evidence_snapshot() -> Dict[str, Any]:
    repo = repo_root()
    doc = load_compliance_controls()
    generated_at = datetime.now(timezone.utc).isoformat()
    items: List[Dict[str, Any]] = []
    for ctrl in doc.get("controls") or []:
        if not isinstance(ctrl, dict):
            continue
        status_raw = str(ctrl.get("status") or "")
        items.append(
            {
                "control_id": str(ctrl.get("id")),
                "framework": str(ctrl.get("framework")),
                "title": str(ctrl.get("title")),
                "status": _CONTROL_STATUS_API.get(status_raw, "missing"),
                "evidence": _evidence_items(ctrl, repo),
                "updated_at": None,
            }
        )
    packs = [
        {
            "pack_id": str(row.get("pack_id")),
            "framework": str(row.get("framework")),
            "created_at": str(row.get("created_at")),
            "size_bytes": int(row.get("size_bytes") or 0),
        }
        for row in _load_index()
    ]
    return {"generated_at": generated_at, "items": items, "packs": packs}


def request_evidence_pack(framework: str) -> Dict[str, Any]:
    repo = repo_root()
    doc = load_compliance_controls()
    pack_key = _normalize_framework_key(framework)
    selected = select_controls(doc, pack_key)
    pack_id = f"{pack_key}-{uuid4().hex[:12]}"
    out_parent = _packs_dir()
    result = build_evidence_pack(doc, pack_key, out_parent=out_parent, zip_pack=True, repo=repo)
    zip_path = result.zip_path
    size_bytes = zip_path.stat().st_size if zip_path and zip_path.is_file() else 0
    created_at = datetime.now(timezone.utc).isoformat()
    row = {
        "pack_id": pack_id,
        "framework": framework,
        "created_at": created_at,
        "size_bytes": size_bytes,
        "zip_path": str(zip_path) if zip_path else "",
        "control_count": result.control_count,
    }
    index = _load_index()
    index.append(row)
    _save_index(index)
    return {
        "pack_id": pack_id,
        "framework": framework,
        "created_at": created_at,
        "size_bytes": size_bytes,
        "control_count": result.control_count,
        "controls_selected": len(selected),
    }


def resolve_pack_download(pack_id: str) -> Optional[Path]:
    for row in _load_index():
        if str(row.get("pack_id")) == pack_id:
            path = Path(str(row.get("zip_path") or ""))
            if path.is_file():
                return path
    return None


def reset_compliance_pack_index_for_tests() -> None:
    path = _index_path()
    if path.is_file():
        path.unlink()
