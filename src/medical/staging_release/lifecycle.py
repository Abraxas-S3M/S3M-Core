"""Install, upgrade, launch, and health for MEDX staging release stores."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.staging_config import clear_fhir_staging_local_config_cache
from src.medical.pilot.rehearsal import MedxPilotRehearsal
from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout
from src.medical.staging_release.manifest import RELEASE_MANIFEST_FILENAME
from src.medical.staging_release.preflight import run_startup_preflight, schema_block_message
from src.medical.staging_release.store_meta import read_store_meta, write_store_meta


def _layout_for_store(store_dir: Path) -> PilotStoreLayout:
    return PilotStoreLayout(store_dir.resolve())


def _ensure_paused_connector_checkpoint(store_dir: Path) -> None:
    checkpoint_path = store_dir / "fhir_staging_checkpoint.db"
    os.environ["S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB"] = str(checkpoint_path)
    clear_fhir_staging_local_config_cache()
    cp = MedxFhirStagingCheckpointStore(db_path=str(checkpoint_path))
    cp.set_processing_stage("idle", run_id=None)


def seed_staging_store(store_dir: Path, *, release_id: str, schema_versions: Dict[str, Any]) -> Dict[str, Any]:
    """Populate synthetic pilot-equivalent state for staging rehearsal."""
    layout = _layout_for_store(store_dir)
    layout.unlink_all()
    layout.ensure_dirs()
    apply_layout(layout)
    rehearsal = MedxPilotRehearsal(layout)
    rehearsal.reset_all_stores()
    result = rehearsal.run_full_rehearsal(write_scorecard=True, run_pytest=False)
    write_store_meta(
        store_dir,
        {
            "release_id": release_id,
            "schema_versions": schema_versions,
            "synthetic_label": "SYNTHETIC_MEDX_STAGING_STORE",
            "checkpoint_anchor": result.get("tracks", {}).get("clinician", {}).get("checkpoint_id"),
        },
    )
    _ensure_paused_connector_checkpoint(store_dir)
    return result


def seed_prior_store_v090(store_dir: Path) -> Dict[str, Any]:
    """Representative prior MEDX staging store (0.9.0 generation)."""
    manifest = json.loads(
        Path("fixtures/medical/staging_release/prior_release_0.9.0.meta.json").read_text(encoding="utf-8")
    )
    stale_schema = {
        "medx_persistence": 4,
        "medx_pet_profile": 4,
        "medx_fhir_staging_checkpoint": 1,
    }
    out = seed_staging_store(store_dir, release_id=str(manifest["release_id"]), schema_versions=stale_schema)
    meta = read_store_meta(store_dir) or {}
    meta["store_generation"] = 0
    write_store_meta(store_dir, meta)
    return out


def install_clean(
    release_dir: Path,
    store_dir: Path,
    *,
    profile_path: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    pre = run_startup_preflight(
        release_dir, store_dir=store_dir, profile_path=profile_path, env=env, upgrade_from_store=False
    )
    if not pre.ok:
        return {"installed": False, "preflight": pre.to_dict(), "message": schema_block_message(pre)}

    manifest = json.loads((release_dir / RELEASE_MANIFEST_FILENAME).read_text(encoding="utf-8"))
    if store_dir.exists():
        shutil.rmtree(store_dir)
    store_dir.mkdir(parents=True)

    bootstrap = release_dir / "bootstrap_store"
    if bootstrap.is_dir():
        shutil.copytree(bootstrap, store_dir, dirs_exist_ok=True)
    else:
        seed_staging_store(
            store_dir,
            release_id=str(manifest["release_id"]),
            schema_versions=dict(manifest.get("schema_versions") or {}),
        )

    _ensure_paused_connector_checkpoint(store_dir)

    write_store_meta(
        store_dir,
        {
            "release_id": manifest["release_id"],
            "schema_versions": manifest.get("schema_versions") or {},
            "synthetic_label": "SYNTHETIC_MEDX_STAGING_STORE",
            "repository_commit": manifest.get("repository_commit"),
        },
    )
    return {
        "installed": True,
        "store_dir": str(store_dir),
        "release_id": manifest["release_id"],
        "preflight": pre.to_dict(),
    }


def upgrade_store(
    release_dir: Path,
    store_dir: Path,
    *,
    profile_path: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Upgrade only after preflight; never wipe store until schema and upgrade path pass.
    """
    if not store_dir.is_dir():
        return {"upgraded": False, "reason": "missing_store"}

    pre = run_startup_preflight(
        release_dir,
        store_dir=store_dir,
        profile_path=profile_path,
        env=env,
        upgrade_from_store=True,
    )
    if not pre.ok:
        return {
            "upgraded": False,
            "preflight": pre.to_dict(),
            "message": schema_block_message(pre),
            "store_preserved": True,
        }

    manifest = json.loads((release_dir / RELEASE_MANIFEST_FILENAME).read_text(encoding="utf-8"))
    meta = read_store_meta(store_dir) or {}
    prior_release = meta.get("release_id")
    meta["release_id"] = manifest["release_id"]
    meta["schema_versions"] = manifest.get("schema_versions") or {}
    meta["upgraded_from"] = prior_release
    write_store_meta(store_dir, meta)

    layout = _layout_for_store(store_dir)
    apply_layout(layout)
    from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton

    clear_medx_store_singleton()
    store = MedxPersistenceStore(str(layout.persistence_db))
    migrated = store.schema_version()
    store.close()
    _ensure_paused_connector_checkpoint(store_dir)

    return {
        "upgraded": True,
        "store_dir": str(store_dir),
        "release_id": manifest["release_id"],
        "persistence_schema": migrated,
        "preflight": pre.to_dict(),
    }


def launch_env(store_dir: Path) -> Dict[str, Any]:
    layout = _layout_for_store(store_dir)
    layout.ensure_dirs()
    env = layout.as_env()
    env["S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB"] = str(store_dir / "fhir_staging_checkpoint.db")
    return {"launch": True, "store_root": str(layout.root), "env": env}


def health_check(store_dir: Path) -> Dict[str, Any]:
    layout = _layout_for_store(store_dir)
    meta = read_store_meta(store_dir)
    db_files = [
        layout.persistence_db,
        layout.profile_db,
        layout.checkpoint_file,
    ]
    present = {p.name: p.is_file() for p in db_files}
    checkpoint_path = store_dir / "fhir_staging_checkpoint.db"
    stage = None
    if checkpoint_path.is_file():
        cp = MedxFhirStagingCheckpointStore(db_path=str(checkpoint_path))
        stage = (cp.get_connector_state() or {}).get("processing_stage")
    ok = all(present.values()) and meta is not None
    return {
        "healthy": ok,
        "store_meta": meta,
        "artifacts_present": present,
        "connector_processing_stage": stage,
    }