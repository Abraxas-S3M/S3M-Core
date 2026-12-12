"""MEDX synthetic staging offline release — packaging and recovery battery."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from src.medical.staging_release.backup import backup_store, restore_store
from src.medical.staging_release.exercise import run_exercise_battery
from src.medical.staging_release.lifecycle import install_clean, seed_prior_store_v090, upgrade_store
from src.medical.staging_release.manifest import verify_manifest_integrity
from src.medical.staging_release.packager import package_staging_release
from src.medical.staging_release.preflight import run_startup_preflight, schema_block_message
from src.medical.staging_release.store_meta import write_store_meta
from src.medical.staging_release.verify_recovery import verify_recovery

_ENV = {
    "S3M_MEDX_API_ENABLED": "true",
    "S3M_MEDX_WORKFLOW_ENABLED": "true",
    "S3M_MEDX_INFERENCE_ENABLED": "false",
}


@pytest.fixture(autouse=True)
def _forbid_nested_pytest(monkeypatch: pytest.MonkeyPatch) -> None:
    """Staging-release battery must not spawn the full MEDX pytest subprocess (MX-36)."""

    real_run = subprocess.run

    def _guarded_run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
        tokens = list(cmd) if isinstance(cmd, (list, tuple)) else [str(cmd)]
        if any("pytest" in str(part) for part in tokens):
            raise AssertionError(f"staging-release tests must not invoke pytest: {tokens!r}")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _guarded_run)


@pytest.fixture(scope="module")
def release_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One synthetic package per module — packaging copies large fixture trees."""
    root = tmp_path_factory.mktemp("staging_release")
    out = root / "release"
    package_staging_release(out)
    return out


def test_package_manifest_and_integrity(release_dir: Path) -> None:
    manifest = json.loads((release_dir / "release_manifest.json").read_text(encoding="utf-8"))
    assert manifest["release_id"] == "medx-staging-synthetic-1.0.0"
    assert manifest["repository_commit"] not in {"", "unknown"}
    assert "medx_engines.yaml" in str(manifest.get("excluded_outside_package"))
    ok = verify_manifest_integrity(release_dir)
    assert ok["ok"] is True


@pytest.mark.slow
def test_clean_install_and_recovery(release_dir: Path, tmp_path: Path) -> None:
    store = tmp_path / "site"
    installed = install_clean(release_dir, store, env=_ENV)
    assert installed["installed"] is True
    pre = run_startup_preflight(release_dir, store_dir=store, env=_ENV)
    assert pre.ok is True
    recovery = verify_recovery(store)
    assert recovery["recovered"] is True
    assert recovery["checks"]["finding_id"]["match"] is True


@pytest.mark.slow
def test_upgrade_from_prior_store(release_dir: Path, tmp_path: Path) -> None:
    store = tmp_path / "prior"
    seed_prior_store_v090(store)
    upgraded = upgrade_store(release_dir, store, env=_ENV)
    assert upgraded["upgraded"] is True
    assert verify_recovery(store)["recovered"] is True


def test_incompatible_schema_blocks_upgrade(release_dir: Path, tmp_path: Path) -> None:
    store = tmp_path / "bad"
    store.mkdir()
    write_store_meta(
        store,
        {
            "release_id": "medx-staging-synthetic-0.9.0",
            "schema_versions": {"medx_pet_profile": 99, "medx_persistence": 4},
        },
    )
    (store / "persistence.db").write_bytes(b"placeholder")
    result = upgrade_store(release_dir, store, env=_ENV)
    assert result["upgraded"] is False
    assert result.get("store_preserved") is True
    msg = schema_block_message(
        run_startup_preflight(release_dir, store_dir=store, env=_ENV, upgrade_from_store=True)
    )
    assert "Incompatible schema" in msg or "Stop activation" in msg


def test_incomplete_release_and_policy_mismatch(release_dir: Path) -> None:
    payload_file = next((release_dir / "payload").rglob("*.yaml"))
    payload_file.unlink()
    broken = verify_manifest_integrity(release_dir)
    assert broken["ok"] is False
    assert broken["reason"] == "incomplete_release"

    manifest_path = release_dir / "release_manifest.json"
    raw = manifest_path.read_text(encoding="utf-8")
    doc = json.loads(raw)
    doc["site_policy_digest"] = "f" * 64
    from src.medical.staging_release.digest import manifest_signing_digest

    doc["integrity"] = {"manifest_sha256": manifest_signing_digest(doc)}
    manifest_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (release_dir / "release_manifest.sha256").write_text(doc["integrity"]["manifest_sha256"] + "\n")
    mismatch = verify_manifest_integrity(release_dir)
    assert mismatch["ok"] is False
    assert mismatch["reason"] == "policy_digest_mismatch"
    manifest_path.write_text(raw, encoding="utf-8")


@pytest.mark.slow
def test_backup_restore_preserves_recovery(release_dir: Path, tmp_path: Path) -> None:
    store = tmp_path / "site"
    install_clean(release_dir, store, env=_ENV)
    archive = tmp_path / "bak.tgz"
    backup_store(store, archive)
    target = tmp_path / "restored"
    restore_store(target, archive, wipe=True)
    assert verify_recovery(target)["recovered"] is True


@pytest.mark.slow
def test_exercise_battery(release_dir: Path, tmp_path: Path) -> None:
    body = run_exercise_battery(release_dir, tmp_path / "exercise_work")
    assert body["failed"] == 0, body["results"]
