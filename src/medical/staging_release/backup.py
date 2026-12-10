"""Backup and restore for isolated MEDX staging stores."""

from __future__ import annotations

import json
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.medical.staging_release.store_meta import STORE_META_FILENAME


def backup_store(store_dir: Path, archive_path: Path) -> Dict[str, Any]:
    store_dir = store_dir.resolve()
    archive_path = archive_path.resolve()
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    members: List[str] = []
    with tarfile.open(archive_path, "w:gz") as tar:
        for fp in sorted(store_dir.rglob("*")):
            if fp.is_file():
                arc = fp.relative_to(store_dir).as_posix()
                tar.add(fp, arcname=arc)
                members.append(arc)
    manifest = {
        "synthetic_label": "SYNTHETIC_MEDX_STAGING_BACKUP",
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "store_dir": str(store_dir),
        "member_count": len(members),
        "includes_store_meta": STORE_META_FILENAME in [Path(m).name for m in members],
    }
    sidecar = archive_path.with_suffix(archive_path.suffix + ".json")
    sidecar.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"archive": str(archive_path), "manifest": manifest}


def restore_store(store_dir: Path, archive_path: Path, *, wipe: bool = True) -> Dict[str, Any]:
    store_dir = store_dir.resolve()
    archive_path = archive_path.resolve()
    if wipe and store_dir.exists():
        for fp in sorted(store_dir.rglob("*"), reverse=True):
            if fp.is_file():
                fp.unlink()
    store_dir.mkdir(parents=True, exist_ok=True)
    extracted = 0
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            dest = store_dir / member.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(member)
            if src is None:
                continue
            dest.write_bytes(src.read())
            extracted += 1
    return {"restored_to": str(store_dir), "files": extracted}