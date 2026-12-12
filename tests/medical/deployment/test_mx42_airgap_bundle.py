"""MX-42 air-gap bundle manifest writer (no downloads)."""

from __future__ import annotations

from pathlib import Path

from scripts.medical.build_airgap_bundle import build_manifest, verify_bundle


def test_build_and_verify_airgap_manifest(tmp_path: Path) -> None:
    out = tmp_path / "bundle"
    manifest = build_manifest(output_dir=out, profile_id="onprem_airgapped")
    assert (out / "manifest.json").is_file()
    assert (out / "SHA256SUMS").is_file()
    assert manifest["deployment_profile"] == "onprem_airgapped"
    verify = verify_bundle(out)
    assert verify["ok"] is True
