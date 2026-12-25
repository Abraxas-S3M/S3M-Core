"""GPU and inference-runtime compatibility matrix for Sovereign Nine checkpoints."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

_DEFAULT_PROFILES = Path("configs/sovereign_nine/gpu_deployment_profiles.yaml")


@dataclass(frozen=True)
class GpuDeploymentProfile:
    profile_id: str
    model_id: str
    min_gpus: int
    min_vram_gb_per_gpu: int
    recommended_gpu_classes: Tuple[str, ...]
    inference_runtime: str
    runtime_status: str
    tensor_parallel: int
    max_context_tokens: int
    notes: str

    def satisfies_hardware(self, *, gpu_count: int, vram_gb_per_gpu: int, gpu_class: str) -> bool:
        if gpu_count < self.min_gpus:
            return False
        if vram_gb_per_gpu < self.min_vram_gb_per_gpu:
            return False
        if self.recommended_gpu_classes and gpu_class:
            return gpu_class.upper() in {c.upper() for c in self.recommended_gpu_classes}
        return True


def load_gpu_profiles(path: str | Path = _DEFAULT_PROFILES) -> Dict[str, GpuDeploymentProfile]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    root = doc.get("sovereign_nine_gpu_profiles") or {}
    profiles_raw = root.get("profiles") or []
    out: Dict[str, GpuDeploymentProfile] = {}
    for row in profiles_raw:
        if not isinstance(row, dict):
            continue
        pid = str(row.get("profile_id") or "").strip()
        if not pid:
            continue
        classes = tuple(str(x).strip() for x in (row.get("recommended_gpu_classes") or []) if str(x).strip())
        out[pid] = GpuDeploymentProfile(
            profile_id=pid,
            model_id=str(row.get("model_id") or "").strip(),
            min_gpus=int(row.get("min_gpus") or 1),
            min_vram_gb_per_gpu=int(row.get("min_vram_gb_per_gpu") or 0),
            recommended_gpu_classes=classes,
            inference_runtime=str(row.get("inference_runtime") or "vllm").strip(),
            runtime_status=str(row.get("runtime_status") or "candidate_unverified").strip(),
            tensor_parallel=int(row.get("tensor_parallel") or 1),
            max_context_tokens=int(row.get("max_context_tokens") or 32768),
            notes=str(row.get("notes") or "").strip(),
        )
    return out


def profile_for_model(
    profiles: Mapping[str, GpuDeploymentProfile],
    *,
    model_id: str,
    profile_id: Optional[str] = None,
) -> Optional[GpuDeploymentProfile]:
    if profile_id and profile_id in profiles:
        return profiles[profile_id]
    for prof in profiles.values():
        if prof.model_id == model_id:
            return prof
    return None


def integration_priority_hardware_summary(
    profiles: Mapping[str, GpuDeploymentProfile],
    model_ids: Sequence[str],
) -> List[Dict[str, object]]:
    """Operator-facing summary of GPU/runtime needs (no workload launch)."""
    rows: List[Dict[str, object]] = []
    for mid in model_ids:
        prof = profile_for_model(profiles, model_id=mid)
        if prof is None:
            rows.append({"model_id": mid, "profile": None})
            continue
        rows.append(
            {
                "model_id": mid,
                "profile_id": prof.profile_id,
                "min_gpus": prof.min_gpus,
                "min_vram_gb_per_gpu": prof.min_vram_gb_per_gpu,
                "recommended_gpu_classes": list(prof.recommended_gpu_classes),
                "inference_runtime": prof.inference_runtime,
                "runtime_status": prof.runtime_status,
                "tensor_parallel": prof.tensor_parallel,
            }
        )
    return rows