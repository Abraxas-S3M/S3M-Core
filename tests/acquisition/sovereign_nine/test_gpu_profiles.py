"""GPU deployment profile matrix for integration priority models."""

from __future__ import annotations

from src.acquisition.sovereign_nine.active.gpu_profiles import load_gpu_profiles, profile_for_model


def test_priority_profiles_declare_multi_gpu_vllm() -> None:
    profiles = load_gpu_profiles()
    for mid in ("gpt_oss_120b", "mistral_small_4", "devstral_2", "nemotron_3_super"):
        prof = profile_for_model(profiles, model_id=mid)
        assert prof is not None
        assert prof.min_gpus >= 2
        assert prof.min_vram_gb_per_gpu >= 80
        assert prof.inference_runtime.startswith("vllm")