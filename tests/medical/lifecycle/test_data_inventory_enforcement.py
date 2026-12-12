"""MX-44 — data inventory must list every discovered MEDX store."""

from __future__ import annotations

from pathlib import Path

from src.medical.lifecycle.inventory import (
    discover_medx_stores,
    load_data_inventory,
    validate_inventory_complete,
)


def test_inventory_matches_discovered_stores() -> None:
    discovered = discover_medx_stores()
    inventory = load_data_inventory()
    gaps = validate_inventory_complete(inventory, discovered=discovered)
    assert not gaps, gaps


def test_inventory_entries_have_retention_and_classes() -> None:
    inventory = load_data_inventory()
    for store in inventory.stores:
        assert store.path_pattern.startswith("data/")
        assert store.retention_rule_id
        assert store.data_classes


def test_inventory_scan_script_check_mode() -> None:
    repo = Path(__file__).resolve().parents[3]
    script = repo / "scripts" / "medical" / "data_inventory_scan.py"
    assert script.is_file()
