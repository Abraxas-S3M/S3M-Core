"""MEDX model registry tests."""

from __future__ import annotations

from src.medical.registry import MedxModelRegistry


def test_registry_lists_gated_models() -> None:
    reg = MedxModelRegistry.from_config()
    assert reg.get("medgemma_2_e4b") is not None
    gated = [e for e in reg.entries if e.gated_access]
    assert len(gated) >= 2


def test_catalog_models_have_active_locks() -> None:
    reg = MedxModelRegistry.from_config()
    for entry in reg.entries:
        if entry.manifest_path:
            assert reg.get_locked_version(entry.model_id) is not None


def test_lechonk_reference_not_duplicated() -> None:
    reg = MedxModelRegistry.from_config()
    lechonk = reg.get("lechonk_fp8_existing")
    assert lechonk is not None
    assert lechonk.existing_r2_prefix.startswith("mistral-le-chonk/")
    assert lechonk.inference_enabled is False
