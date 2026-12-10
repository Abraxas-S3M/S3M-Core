"""SQLite backup and restore for MEDX-local staging pilot stores (synthetic only)."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.fhir.staging_config import load_fhir_staging_local_config, resolve_operator_paths, staging_profile_block


def _pilot_db_paths(repo_root: Optional[Path] = None) -> List[Path]:
    root = repo_root or Path(__file__).resolve().parents[3]
    paths_block = staging_profile_block().get("isolated_database_paths") or {}
    if not isinstance(paths_block, dict):
        return []
    out: List[Path] = []
    for rel in paths_block.values():
        if rel:
            out.append((root / str(rel)).resolve())
    return out


def backup_store_files(
    paths: List[str],
    *,
    label: str = "pre-drill",
    backup_dir: Optional[str] = None,
) -> Dict[str, Any]:
    dest_root = Path(backup_dir or "data/medical/pilot/backups")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_root / f"{label}-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    copied: List[str] = []
    for raw in paths:
        src = Path(raw)
        if src.is_file():
            target = dest / src.name
            shutil.copy2(src, target)
            copied.append(str(target))
    return {"backup_dir": str(dest), "files": copied, "label": label}


def backup_pilot_stores(
    *,
    label: str = "pre-drill",
    backup_dir: Optional[str] = None,
    repo_root: Optional[Path] = None,
) -> Dict[str, Any]:
    op = resolve_operator_paths()
    dest_root = Path(backup_dir or op.get("backup_dir") or "data/medical/pilot/backups")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_root / f"{label}-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    copied: List[str] = []
    for src in _pilot_db_paths(repo_root):
        if src.is_file():
            target = dest / src.name
            shutil.copy2(src, target)
            copied.append(str(target))
    return {"backup_dir": str(dest), "files": copied, "label": label}


def restore_pilot_stores(
    *,
    backup_dir: str,
    repo_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Restore pilot SQLite files from a prior backup snapshot."""
    src_dir = Path(backup_dir)
    if not src_dir.is_dir():
        return {"restored": False, "error_code": "backup_missing"}
    restored: List[str] = []
    for db_path in _pilot_db_paths(repo_root):
        candidate = src_dir / db_path.name
        if candidate.is_file():
            db_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, db_path)
            restored.append(str(db_path))
    return {"restored": bool(restored), "files": restored, "backup_dir": str(src_dir)}


def staging_profile_snapshot() -> Dict[str, Any]:
    cfg = load_fhir_staging_local_config()
    return {
        "profile_id": str(cfg.get("profile_id") or ""),
        "operational_status": str(cfg.get("operational_status") or ""),
        "connector_enabled": bool((cfg.get("connector") or {}).get("enabled")),
    }