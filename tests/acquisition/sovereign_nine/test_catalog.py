"""Offline tests for Sovereign Nine acquisition catalog."""

from __future__ import annotations

from pathlib import Path

from src.acquisition.sovereign_nine.catalog import load_catalog, validate_destination_policy

REPO = Path(__file__).resolve().parents[3]
CATALOG = REPO / "configs" / "sovereign_nine" / "acquisition_catalog.yaml"


def test_catalog_has_nine_models() -> None:
    catalog = load_catalog(CATALOG)
    assert len(catalog.models) == 9
    assert catalog.bucket == "s3m-vault"
    assert catalog.root_prefix == "s3m-core-models/"


def test_destination_policy_rejects_tigon() -> None:
    catalog = load_catalog(CATALOG)
    assert "tigon" in catalog.forbidden_destination_names
    assert validate_destination_policy(catalog) == []


def test_transfer_priority_matches_phase1_order() -> None:
    catalog = load_catalog(CATALOG)
    assert catalog.transfer_priority[:3] == ["gpt_oss_120b", "mistral_small_4", "devstral_2"]