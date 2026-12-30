"""Allied models preserved outside Sovereign Nine core nine."""

from __future__ import annotations

from src.acquisition.sovereign_nine.allied_catalog import load_allied_catalog


def test_allied_catalog_preserves_devstral_and_retired_meta() -> None:
    catalog = load_allied_catalog()
    ids = {m.model_id for m in catalog.models}
    assert ids == {"devstral_2", "llama_4_maverick", "muse_spark_open"}
    dev = catalog.model_by_id("devstral_2")
    assert dev is not None
    assert dev.expected_weight_shard_count == 27
    assert dev.quarantine_prefix.endswith("devstral-2/")