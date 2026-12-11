"""Acquisition preflight tests."""

from __future__ import annotations

from src.medical.acquisition.preflight import run_acquisition_preflight
from src.medical.config import load_sources_catalog


def test_preflight_catalog_offline_skip_r2() -> None:
    report = run_acquisition_preflight(skip_r2=True)
    assert report.stage == load_sources_catalog().get("stage")
    names = {c.name for c in report.checks}
    assert "storage_prefixes" in names
    assert "disk_headroom" in names
