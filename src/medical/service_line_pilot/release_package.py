"""Verify pinned offline release package digests before service-line rehearsal."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from src.medical.service_line_pilot.constants import OFFLINE_RELEASE_MANIFEST


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_offline_release_package(
    manifest_path: Path | None = None,
) -> Dict[str, Any]:
    """Mission: fail closed when fixture or policy bytes drift from approved package."""
    manifest_file = manifest_path or OFFLINE_RELEASE_MANIFEST
    root = _repo_root()
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    expected: Dict[str, str] = dict(manifest.get("artifacts") or {})
    mismatches: List[Dict[str, str]] = []
    verified: List[Dict[str, str]] = []
    for rel, want in sorted(expected.items()):
        path = root / rel
        if not path.is_file():
            mismatches.append({"path": rel, "reason": "missing"})
            continue
        got = _sha256_file(path)
        row = {"path": rel, "sha256": got}
        if got != want:
            mismatches.append({**row, "expected": want, "reason": "digest_mismatch"})
        else:
            verified.append(row)
    package_digest = hashlib.sha256(
        json.dumps(expected, sort_keys=True).encode("utf-8")
    ).hexdigest()
    ok = len(mismatches) == 0
    return {
        "ok": ok,
        "package_schema": manifest.get("package_schema"),
        "package_version": manifest.get("package_version"),
        "package_digest_sha256": package_digest,
        "site_profiles": list(manifest.get("site_profiles") or []),
        "verified_count": len(verified),
        "mismatches": mismatches,
        "verified_artifacts": verified,
        "manifest_path": str(manifest_file),
    }