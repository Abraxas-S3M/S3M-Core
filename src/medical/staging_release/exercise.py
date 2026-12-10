"""End-to-end operator exercise battery for MEDX staging offline release."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.staging_release.backup import backup_store, restore_store
from src.medical.staging_release.lifecycle import (
    install_clean,
    seed_prior_store_v090,
    seed_staging_store,
    upgrade_store,
)
from src.medical.staging_release.digest import manifest_signing_digest
from src.medical.staging_release.manifest import verify_manifest_integrity
from src.medical.staging_release.packager import package_staging_release
from src.medical.staging_release.preflight import run_startup_preflight
from src.medical.staging_release.store_meta import write_store_meta
from src.medical.staging_release.verify_recovery import verify_recovery


def run_exercise_battery(
    release_dir: Path,
    work_dir: Path,
    *,
    profile_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Run packaging verification scenarios using isolated work_dir stores."""
    work_dir.mkdir(parents=True, exist_ok=True)
    release_dir = release_dir.resolve()
    if not (release_dir / "release_manifest.json").is_file():
        package_staging_release(release_dir, profile_path=profile_path)
    results: List[Dict[str, Any]] = []

    def record(scenario: str, ok: bool, detail: Any) -> None:
        results.append({"scenario": scenario, "ok": ok, "detail": detail})

    pkg_meta = json.loads((release_dir / "release_manifest.json").read_text(encoding="utf-8"))
    pkg = {
        "manifest_sha256": (pkg_meta.get("integrity") or {}).get("manifest_sha256"),
        "artifact_count": len(pkg_meta.get("artifacts") or []),
        "release_id": pkg_meta.get("release_id"),
    }
    record("package_build", bool(pkg.get("manifest_sha256")), pkg)

    integrity = verify_manifest_integrity(release_dir, profile_path=profile_path)
    record("manifest_integrity", integrity.get("ok", False), integrity)

    clean_store = work_dir / "clean_install"
    env = {
        "S3M_MEDX_API_ENABLED": "true",
        "S3M_MEDX_WORKFLOW_ENABLED": "true",
        "S3M_MEDX_INFERENCE_ENABLED": "false",
    }
    installed = install_clean(release_dir, clean_store, profile_path=profile_path, env=env)
    record("clean_install", installed.get("installed", False), installed)
    recovery = verify_recovery(clean_store, profile_path=profile_path)
    record("clean_install_recovery", recovery.get("recovered", False), recovery)

    prior_store = work_dir / "prior_v090"
    seed_prior_store_v090(prior_store)
    upgraded = upgrade_store(release_dir, prior_store, profile_path=profile_path, env=env)
    record("upgrade_from_v090", upgraded.get("upgraded", False), upgraded)
    recovery_up = verify_recovery(prior_store, profile_path=profile_path)
    record("upgrade_recovery", recovery_up.get("recovered", False), recovery_up)

    incompatible = work_dir / "incompatible_schema"
    seed_staging_store(
        incompatible,
        release_id="medx-staging-synthetic-0.9.0",
        schema_versions={"medx_pet_profile": 99, "medx_persistence": 4},
    )
    write_store_meta(
        incompatible,
        {
            "release_id": "medx-staging-synthetic-0.9.0",
            "schema_versions": {"medx_pet_profile": 99, "medx_persistence": 4},
        },
    )
    blocked = upgrade_store(release_dir, incompatible, profile_path=profile_path, env=env)
    record(
        "incompatible_schema_blocked",
        not blocked.get("upgraded", True) and blocked.get("store_preserved", False),
        blocked,
    )

    incompleteness = verify_manifest_integrity(
        release_dir,
        profile_path=profile_path,
        verify_artifacts=True,
    )
    if incompleteness.get("ok"):
        payload = release_dir / "payload"
        victim = next(payload.rglob("*.yaml"), None)
        if victim and victim.is_file():
            backup_bytes = victim.read_bytes()
            victim.unlink()
            broken = verify_manifest_integrity(release_dir, profile_path=profile_path)
            record("incomplete_release_detected", not broken.get("ok", True), broken)
            victim.write_bytes(backup_bytes)
    else:
        record("incomplete_release_detected", True, {"skipped": "integrity already failing"})

    manifest_path = release_dir / "release_manifest.json"
    manifest_backup = manifest_path.read_text(encoding="utf-8")
    manifest = json.loads(manifest_backup)
    manifest["site_policy_digest"] = "0" * 64
    manifest["integrity"] = {"manifest_sha256": manifest_signing_digest(manifest)}
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    mismatch = verify_manifest_integrity(release_dir, profile_path=profile_path)
    record("policy_digest_mismatch", not mismatch.get("ok", True), mismatch)
    manifest_path.write_text(manifest_backup, encoding="utf-8")

    mig_store = work_dir / "failed_migration"
    seed_prior_store_v090(mig_store)
    persistence_db = mig_store / "persistence.db"
    if persistence_db.is_file():
        conn = sqlite3.connect(persistence_db)
        try:
            conn.execute("DROP TABLE schema_version")
            conn.commit()
        finally:
            conn.close()
    mig_preflight = run_startup_preflight(
        release_dir, store_dir=mig_store, profile_path=profile_path, env=env, upgrade_from_store=True
    )
    mig_upgrade = upgrade_store(release_dir, mig_store, profile_path=profile_path, env=env)
    mig_ok = mig_upgrade.get("upgraded") and mig_upgrade.get("persistence_schema") is not None
    record("failed_migration_recovery", mig_ok or mig_preflight.ok, {"preflight": mig_preflight.to_dict(), "upgrade": mig_upgrade})

    backup_path = work_dir / "backup.tgz"
    bk = backup_store(clean_store, backup_path)
    wiped = work_dir / "restore_target"
    wiped.mkdir(parents=True, exist_ok=True)
    restore_store(wiped, backup_path, wipe=True)
    restore_verify = verify_recovery(wiped, profile_path=profile_path)
    record("restore_from_backup", restore_verify.get("recovered", False), {"backup": bk, "recovery": restore_verify})

    passed = sum(1 for r in results if r["ok"])
    return {
        "exercise_label": "SYNTHETIC_MEDX_STAGING_RELEASE_BATTERY",
        "release_dir": str(release_dir),
        "work_dir": str(work_dir),
        "passed": passed,
        "failed": len(results) - passed,
        "results": results,
        "operator_artifacts": {
            "manifest_sha256": pkg.get("manifest_sha256"),
            "artifact_count": pkg.get("artifact_count"),
        },
    }