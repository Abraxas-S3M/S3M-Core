"""Active integration registry merges catalog, admission, and vault paths."""

from __future__ import annotations

from src.acquisition.sovereign_nine.active.registry import load_active_registry


def test_priority_models_have_engine_and_gpu_profile() -> None:
    reg = load_active_registry()
    for mid in ("gpt_oss_120b", "mistral_small_4", "devstral_2", "nemotron_3_super"):
        row = reg.model_by_id(mid)
        assert row is not None
        assert row.engine_id.startswith("sovereign_")
        assert row.gpu_profile_id
        assert row.approved_prefix.endswith("/v1/")
        assert "01-quarantine-original" in row.quarantine_prefix


def test_inference_gate_defaults_closed() -> None:
    reg = load_active_registry()
    assert reg.inference_activation_gate is True
    assert reg.preserve_quarantine_original is True
    assert reg.project_tigon_isolated is True