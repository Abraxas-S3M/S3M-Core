"""Catalog declares active pathway while keeping execution disabled."""

from __future__ import annotations

from pathlib import Path

import yaml

CATALOG = Path("configs/sovereign_nine/acquisition_catalog.yaml")


def test_catalog_phase_3_active_prep() -> None:
    doc = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    root = doc["sovereign_nine_acquisition"]
    assert root["stage"] == "phase_3_active_integration_prep"
    admission = root["admission"]
    assert admission["preserve_quarantine"] is True
    assert admission["allow_model_execution"] is False
    assert admission["active_pathway_defined"] is True