"""Vault tier layout for Sovereign Nine (quarantine preserved)."""

from __future__ import annotations

from pathlib import Path

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.vault_layout import (
    approved_version_prefix,
    quarantine_prefix_for,
    runtime_version_prefix,
    tier_prefixes,
)

CATALOG = Path("configs/sovereign_nine/acquisition_catalog.yaml")


def test_tier_prefixes_match_phase_doc() -> None:
    catalog = load_catalog(CATALOG)
    tiers = tier_prefixes(catalog)
    assert tiers.quarantine_original == "s3m-core-models/01-quarantine-original/"
    assert tiers.approved == "s3m-core-models/03-approved/"
    assert tiers.runtime == "s3m-core-models/04-runtime/"


def test_approved_prefix_does_not_replace_quarantine() -> None:
    catalog = load_catalog(CATALOG)
    entry = catalog.model_by_id("gpt_oss_120b")
    assert entry is not None
    q = quarantine_prefix_for(entry)
    assert q.startswith("s3m-core-models/01-quarantine-original/")
    approved = approved_version_prefix(catalog, entry, "v1")
    runtime = runtime_version_prefix(catalog, entry, "v1")
    assert approved == "s3m-core-models/03-approved/gpt-oss-120b/v1/"
    assert runtime == "s3m-core-models/04-runtime/gpt-oss-120b/v1/"
    assert q != approved