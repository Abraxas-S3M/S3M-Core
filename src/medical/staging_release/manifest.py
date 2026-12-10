"""Release manifest for MEDX synthetic staging offline bundles."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION as PERSISTENCE_SCHEMA
from src.medical.pet.schema import CURRENT_SCHEMA_VERSION as PET_SCHEMA
from src.medical.staging_release.config import load_staging_release_profile, repo_root
from src.medical.staging_release.digest import (
    fixture_root_digest,
    manifest_signing_digest,
    policy_digest,
    sha256_bytes,
    sha256_file,
)

RELEASE_MANIFEST_FILENAME = "release_manifest.json"
MANIFEST_SHA256_FILENAME = "release_manifest.sha256"
OPERATOR_COMMANDS_FILENAME = "operator_commands.json"


def _git_commit(root: Path) -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _read_dependency_pins(pin_path: Path) -> Dict[str, str]:
    pins: Dict[str, str] = {}
    if not pin_path.is_file():
        return pins
    for line in pin_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "==" in line:
            name, ver = line.split("==", 1)
            pins[name.strip()] = ver.strip()
    return pins


def build_release_manifest(
    *,
    payload_root: Path,
    profile_path: Optional[str] = None,
    artifact_entries: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Construct manifest from packaged payload tree (paths relative to payload_root)."""
    profile = load_staging_release_profile(profile_path)
    root = repo_root()
    site_paths = profile.site_policy_paths
    pol_digest = policy_digest(site_paths)
    fx_digest = fixture_root_digest(profile.fixture_roots, repo_root=root)

    schema_versions = dict(profile.schema_versions)
    schema_versions.setdefault("medx_persistence", PERSISTENCE_SCHEMA)
    schema_versions.setdefault("medx_pet_profile", PET_SCHEMA)

    entries = list(artifact_entries or [])
    if not entries and payload_root.is_dir():
        for fp in sorted(payload_root.rglob("*")):
            if fp.is_file():
                rel = fp.relative_to(payload_root).as_posix()
                entries.append({"path": rel, "sha256": sha256_file(fp)})

    body: Dict[str, Any] = {
        "domain": "medx",
        "synthetic_label": "SYNTHETIC_MEDX_STAGING_OFFLINE_RELEASE",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "repository_commit": _git_commit(root),
        "release_id": profile.release_id,
        "manifest_schema_version": profile.manifest_schema_version,
        "upgrade_path": {
            "from_release_ids": list(profile.prior_supported_release_ids),
            "to_release_id": profile.release_id,
        },
        "dependency_versions": _read_dependency_pins(profile.dependency_pin_path),
        "schema_versions": schema_versions,
        "site_policy_digest": pol_digest,
        "fixture_digests": fx_digest,
        "required_feature_flags": profile.required_feature_flags,
        "excluded_outside_package": list(profile.excluded_payload_globs),
        "stable_recovery_identities": profile.stable_identities,
        "artifacts": entries,
        "integrity": {},
    }
    signing = manifest_signing_digest(body)
    body["integrity"] = {"manifest_sha256": signing}
    return body


def write_manifest_bundle(release_dir: Path, manifest: Mapping[str, Any]) -> Tuple[Path, Path]:
    release_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = release_dir / RELEASE_MANIFEST_FILENAME
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    digest_path = release_dir / MANIFEST_SHA256_FILENAME
    digest_path.write_text(str(manifest["integrity"]["manifest_sha256"]) + "\n", encoding="utf-8")
    return manifest_path, digest_path


def verify_manifest_integrity(
    release_dir: Path,
    *,
    profile_path: Optional[str] = None,
    verify_artifacts: bool = True,
) -> Dict[str, Any]:
    """Fail closed when manifest, policy digest, or payload files do not match."""
    profile = load_staging_release_profile(profile_path)
    manifest_path = release_dir / RELEASE_MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {"ok": False, "reason": "missing_manifest", "path": str(manifest_path)}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = (manifest.get("integrity") or {}).get("manifest_sha256")
    computed = manifest_signing_digest(manifest)
    if not expected or expected != computed:
        return {"ok": False, "reason": "manifest_tampered", "expected": expected, "computed": computed}

    sidecar = release_dir / MANIFEST_SHA256_FILENAME
    if sidecar.is_file():
        side = sidecar.read_text(encoding="utf-8").strip()
        if side != expected:
            return {"ok": False, "reason": "sidecar_mismatch", "sidecar": side, "manifest": expected}

    try:
        live_policy = policy_digest(profile.site_policy_paths)
    except FileNotFoundError as exc:
        return {"ok": False, "reason": "site_policy_missing", "detail": str(exc)}

    if manifest.get("site_policy_digest") != live_policy:
        return {
            "ok": False,
            "reason": "policy_digest_mismatch",
            "manifest_digest": manifest.get("site_policy_digest"),
            "live_digest": live_policy,
        }

    payload_root = release_dir / "payload"
    missing: List[str] = []
    bad_hash: List[str] = []
    if verify_artifacts:
        for entry in manifest.get("artifacts") or []:
            rel = str(entry.get("path") or "")
            want = str(entry.get("sha256") or "")
            fp = payload_root / rel
            if not fp.is_file():
                missing.append(rel)
                continue
            if sha256_file(fp) != want:
                bad_hash.append(rel)

    if missing:
        return {"ok": False, "reason": "incomplete_release", "missing": missing}
    if bad_hash:
        return {"ok": False, "reason": "artifact_digest_mismatch", "paths": bad_hash}

    return {"ok": True, "release_id": manifest.get("release_id"), "repository_commit": manifest.get("repository_commit")}