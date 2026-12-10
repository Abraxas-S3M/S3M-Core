"""Startup preflight for MEDX staging release activation."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.staging_release.config import load_staging_release_profile
from src.medical.staging_release.manifest import RELEASE_MANIFEST_FILENAME, verify_manifest_integrity
from src.medical.staging_release.store_meta import read_store_meta


@dataclass
class PreflightReport:
    ok: bool
    checks: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "checks": self.checks}


def _add(checks: List[Dict[str, Any]], check_id: str, ok: bool, detail: Any) -> None:
    checks.append({"check_id": check_id, "ok": ok, "detail": detail})


def run_startup_preflight(
    release_dir: Path,
    *,
    store_dir: Optional[Path] = None,
    profile_path: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    verify_artifacts: bool = True,
    upgrade_from_store: bool = False,
) -> PreflightReport:
    """
    Mission: block activation when manifest, policy, flags, or schema contract fail.
    """
    checks: List[Dict[str, Any]] = []
    profile = load_staging_release_profile(profile_path)
    manifest_path = release_dir / RELEASE_MANIFEST_FILENAME
    if not manifest_path.is_file():
        _add(checks, "manifest_present", False, {"path": str(manifest_path)})
        return PreflightReport(ok=False, checks=checks)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    _add(checks, "manifest_present", True, {"release_id": manifest.get("release_id")})

    integrity = verify_manifest_integrity(release_dir, profile_path=profile_path, verify_artifacts=verify_artifacts)
    _add(checks, "manifest_integrity", integrity.get("ok", False), integrity)
    if not integrity.get("ok"):
        return PreflightReport(ok=False, checks=checks)

    env_map = dict(os.environ)
    if env:
        env_map.update(env)
    flag_ok = True
    flag_detail: Dict[str, Any] = {}
    for key, want in profile.required_feature_flags.items():
        got = (env_map.get(key) or "").strip().lower()
        want_norm = want.strip().lower()
        match = got in {want_norm, "1", "true", "yes", "on"} if want_norm == "true" else got == want_norm
        flag_detail[key] = {"want": want, "got": env_map.get(key), "match": match}
        flag_ok = flag_ok and match
    _add(checks, "feature_flags", flag_ok, flag_detail)
    if not flag_ok:
        return PreflightReport(ok=False, checks=checks)

    if upgrade_from_store and store_dir:
        meta = read_store_meta(store_dir)
        if not meta:
            _add(checks, "prior_store_meta", False, "missing staging_release_meta.json")
            return PreflightReport(ok=False, checks=checks)
        from_id = str(meta.get("release_id") or "")
        allowed = set(manifest.get("upgrade_path", {}).get("from_release_ids") or [])
        upgrade_ok = from_id in allowed
        _add(
            checks,
            "upgrade_path",
            upgrade_ok,
            {"from_release_id": from_id, "allowed": sorted(allowed)},
        )
        if not upgrade_ok:
            return PreflightReport(ok=False, checks=checks)

        store_schema = meta.get("schema_versions") or {}
        manifest_schema = manifest.get("schema_versions") or {}
        for key, want in manifest_schema.items():
            if key not in store_schema:
                continue
            got = store_schema[key]
            if isinstance(want, int) and isinstance(got, int):
                if got > want:
                    _add(
                        checks,
                        "schema_compatible",
                        False,
                        {
                            "field": key,
                            "store": got,
                            "release": want,
                            "reason": "store_schema_newer_than_release",
                        },
                    )
                    return PreflightReport(ok=False, checks=checks)
                continue
            if str(got) != str(want):
                _add(
                    checks,
                    "schema_compatible",
                    False,
                    {"field": key, "store": got, "release": want, "reason": "schema_token_mismatch"},
                )
                return PreflightReport(ok=False, checks=checks)
        _add(checks, "schema_compatible", True, {"store_schema": store_schema})

    _add(checks, "activation_allowed", True, {"release_id": manifest.get("release_id")})
    return PreflightReport(ok=True, checks=checks)


def schema_block_message(report: PreflightReport) -> str:
    for row in report.checks:
        if row.get("check_id") == "schema_compatible" and not row.get("ok"):
            detail = row.get("detail") or {}
            return (
                f"Incompatible schema: {detail.get('field')} "
                f"store={detail.get('store')} release={detail.get('release')}. "
                "Stop activation; do not replace usable state."
            )
        if row.get("check_id") == "policy_digest_mismatch" or (
            row.get("check_id") == "manifest_integrity"
            and (row.get("detail") or {}).get("reason") == "policy_digest_mismatch"
        ):
            return "Site policy digest mismatch. Stop activation before replacing state."
    return "Preflight failed — activation denied."