"""Acquisition preflight tests."""

from __future__ import annotations

from src.medical.acquisition.preflight import run_acquisition_preflight


def test_preflight_catalog_offline_skip_r2() -> None:
    report = run_acquisition_preflight(skip_r2=True)
    assert report.stage == "catalog_only"
    names = {c.name for c in report.checks}
    assert "storage_prefixes" in names
    assert "disk_headroom" in names