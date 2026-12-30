"""Offline tests for Sovereign Nine acquisition catalog."""

from __future__ import annotations

from pathlib import Path

from src.acquisition.sovereign_nine.catalog import (
    _TARGET_AGGREGATE_PARAMETERS_B,
    aggregate_parameters_billions,
    load_catalog,
    validate_destination_policy,
)

REPO = Path(__file__).resolve().parents[3]
CATALOG = REPO / "configs" / "sovereign_nine" / "acquisition_catalog.yaml"


def test_catalog_has_nine_model_families() -> None:
    catalog = load_catalog(CATALOG)
    assert len(catalog.models) == 9
    assert catalog.bucket == "s3m-vault"
    assert catalog.root_prefix == "s3m-core-models/"
    ids = {m.model_id for m in catalog.models}
    assert "mistral_large_4_le_chonk" in ids
    assert "phi3_medium" not in ids


def test_destination_policy_rejects_tigon() -> None:
    catalog = load_catalog(CATALOG)
    assert "tigon" in catalog.forbidden_destination_names
    assert validate_destination_policy(catalog) == []


def test_transfer_priority_starts_with_gpt_oss() -> None:
    catalog = load_catalog(CATALOG)
    assert catalog.transfer_priority[0] == "gpt_oss_120b"
    assert catalog.transfer_priority[-1] == "mistral_large_4_le_chonk"


def test_quarantine_paths_use_shared_tree() -> None:
    catalog = load_catalog(CATALOG)
    entry = catalog.model_by_id("gpt_oss_120b")
    assert entry is not None
    assert entry.quarantine_prefix == "s3m-core-models/01-quarantine-original/gpt-oss-120b/"


def test_non_meta_core_roster_excludes_meta_and_devstral() -> None:
    catalog = load_catalog(CATALOG)
    ids = {m.model_id for m in catalog.models}
    assert "muse_spark_open" not in ids
    assert "llama_4_maverick" not in ids
    assert "devstral_2" not in ids
    assert {"mistral_large_3", "snowflake_arctic", "grok_1"} <= ids


def test_aggregate_parameters_near_4175_trillion() -> None:
    catalog = load_catalog(CATALOG)
    total_b = aggregate_parameters_billions(catalog)
    assert abs(total_b - _TARGET_AGGREGATE_PARAMETERS_B) < 5.0


def test_mistral_small_4_pins_revision_and_required_files() -> None:
    catalog = load_catalog(CATALOG)
    entry = catalog.model_by_id("mistral_small_4")
    assert entry is not None
    assert entry.pinned_source_revision == "7ecb947bde3885a67436a956c76681660eb32456"  # pragma: allowlist secret
    assert entry.native_precision == "fp8_bf16_mixed"
    assert entry.expected_weight_shard_count == 3
    assert "tekken.json" in entry.required_supporting_files


def test_le_chonk_single_family_with_variants() -> None:
    catalog = load_catalog(CATALOG)
    entry = catalog.model_by_id("mistral_large_4_le_chonk")
    assert entry is not None
    assert entry.integrity_only
    assert len(entry.r2_variants) == 2