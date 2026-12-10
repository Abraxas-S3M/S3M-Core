"""Last verified operator checkpoint for MEDX staging — preserved across failed drills."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from src.medical.fhir.staging_config import resolve_operator_paths


def _checkpoint_path(override: Optional[str] = None) -> Path:
    if override:
        return Path(override)
    env = (os.environ.get("S3M_MEDX_STAGING_VERIFIED_CHECKPOINT") or "").strip()
    if env:
        return Path(env)
    resolved = resolve_operator_paths().get("verified_checkpoint_json")
    if resolved:
        return Path(resolved)
    return Path("data/medical/pilot/medx_staging_verified_checkpoint.json")


def load_verified_checkpoint(*, path: Optional[str] = None) -> Dict[str, Any]:
    p = _checkpoint_path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_verified_checkpoint(payload: Dict[str, Any], *, path: Optional[str] = None) -> Dict[str, Any]:
    """Overwrite only after a successful verification — drills never erase the last good row."""
    p = _checkpoint_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = dict(payload)
    body.setdefault("verified_at", datetime.now(timezone.utc).isoformat())
    p.write_text(json.dumps(body, indent=2, sort_keys=True), encoding="utf-8")
    return {"path": str(p), "verified_at": body["verified_at"]}


def preserve_last_verified_on_failure() -> Dict[str, Any]:
    """Return existing verified checkpoint metadata for operator status (unchanged by failures)."""
    existing = load_verified_checkpoint()
    if not existing:
        return {"present": False}
    return {
        "present": True,
        "verified_at": existing.get("verified_at"),
        "site_id": existing.get("site_id"),
        "canonical_finding_id": existing.get("canonical_finding_id"),
        "connector_cursor": existing.get("connector_cursor"),
    }