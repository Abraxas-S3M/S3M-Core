"""Build MEDX staging offline release directory — fixtures and policies only."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.staging_release.config import load_staging_release_profile, repo_root
from src.medical.staging_release.digest import sha256_file
from src.medical.staging_release.manifest import (
    OPERATOR_COMMANDS_FILENAME,
    build_release_manifest,
    write_manifest_bundle,
)


def _copy_tree_files(src_root: Path, dest_root: Path, *, repo: Path) -> List[Dict[str, str]]:
    entries: List[Dict[str, str]] = []
    for src in sorted(src_root.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(repo)
        dest = dest_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        entries.append({"path": rel.as_posix(), "sha256": sha256_file(dest)})
    return entries


def package_staging_release(
    output_dir: Path,
    *,
    profile_path: Optional[str] = None,
    include_bootstrap_store: bool = False,
    bootstrap_store_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Package synthetic staging payload. Engine binaries and shared deployment configs stay in repo only.
    """
    profile = load_staging_release_profile(profile_path)
    repo = repo_root()
    output_dir = output_dir.resolve()
    payload = output_dir / "payload"
    if payload.exists():
        shutil.rmtree(payload)
    payload.mkdir(parents=True)

    artifact_entries: List[Dict[str, str]] = []

    for policy in profile.site_policy_paths:
        rel = policy.relative_to(repo)
        dest = payload / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(policy, dest)
        artifact_entries.append({"path": rel.as_posix(), "sha256": sha256_file(dest)})

    for fx in profile.fixture_roots:
        artifact_entries.extend(_copy_tree_files(fx, payload, repo=repo))

    pin_src = profile.dependency_pin_path
    if pin_src.is_file():
        rel = pin_src.relative_to(repo)
        dest = payload / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pin_src, dest)
        artifact_entries.append({"path": rel.as_posix(), "sha256": sha256_file(dest)})

    if include_bootstrap_store and bootstrap_store_dir and bootstrap_store_dir.is_dir():
        store_dest = output_dir / "bootstrap_store"
        if store_dest.exists():
            shutil.rmtree(store_dest)
        shutil.copytree(bootstrap_store_dir, store_dest)
        for fp in sorted(store_dest.rglob("*")):
            if fp.is_file():
                rel = fp.relative_to(output_dir).as_posix()
                artifact_entries.append({"path": rel, "sha256": sha256_file(fp)})

    manifest = build_release_manifest(
        payload_root=payload,
        profile_path=profile_path,
        artifact_entries=artifact_entries,
    )
    write_manifest_bundle(output_dir, manifest)

    operator_cmds = _operator_commands_doc(output_dir)
    (output_dir / OPERATOR_COMMANDS_FILENAME).write_text(
        json.dumps(operator_cmds, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "output_dir": str(output_dir),
        "release_id": manifest["release_id"],
        "artifact_count": len(artifact_entries),
        "manifest_sha256": manifest["integrity"]["manifest_sha256"],
        "operator_commands": operator_cmds,
    }


def _operator_commands_doc(release_dir: Path) -> Dict[str, Any]:
    rel = release_dir.as_posix()
    py = "PYTHONPATH=. python3 scripts/medical/medx_staging_release.py"
    return {
        "preflight": f"{py} preflight --release-dir {rel}",
        "install_clean": f"{py} install --release-dir {rel} --store-dir data/medx_staging_release/site",
        "upgrade": f"{py} upgrade --release-dir {rel} --store-dir data/medx_staging_release/site",
        "launch": f"{py} launch --store-dir data/medx_staging_release/site",
        "health": f"{py} health --store-dir data/medx_staging_release/site",
        "backup": f"{py} backup --store-dir data/medx_staging_release/site --output backups/medx_staging.tgz",
        "restore": f"{py} restore --store-dir data/medx_staging_release/site --archive backups/medx_staging.tgz",
        "verify_recovery": f"{py} verify-recovery --store-dir data/medx_staging_release/site",
        "exercise_battery": f"{py} exercise --release-dir {rel} --work-dir /tmp/medx_staging_exercise",
    }