"""Inference health-check specifications (declarative only — no live GPU probes)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from src.acquisition.sovereign_nine.active.gpu_profiles import GpuDeploymentProfile
from src.acquisition.sovereign_nine.active.registry import ActiveModelRecord


@dataclass(frozen=True)
class InferenceHealthSpec:
    model_id: str
    engine_id: str
    checks: List[str]
    endpoint_env_var: str
    timeout_s: int

    def to_dict(self) -> Dict[str, object]:
        return {
            "model_id": self.model_id,
            "engine_id": self.engine_id,
            "checks": list(self.checks),
            "endpoint_env_var": self.endpoint_env_var,
            "timeout_s": self.timeout_s,
        }


def build_health_spec(
    record: ActiveModelRecord,
    profile: Optional[GpuDeploymentProfile],
) -> InferenceHealthSpec:
    """
    Mission readiness probes for operator-run GPU workers.

    Does not open network sockets or shell out to publisher tooling.
    """
    runtime = record.inference_runtime or (profile.inference_runtime if profile else "vllm")
    base_env = f"S3M_SOVEREIGN_{record.model_id.upper()}_VLLM_BASE_URL"
    checks = [
        "artifact_mount_readable",
        "config_json_parseable",
        "tokenizer_sidecar_present",
        f"runtime_stack_declared:{runtime}",
        "admission_manifest_signed",
    ]
    if profile and profile.tensor_parallel > 1:
        checks.append(f"tensor_parallel_expected:{profile.tensor_parallel}")
    return InferenceHealthSpec(
        model_id=record.model_id,
        engine_id=record.engine_id,
        checks=checks,
        endpoint_env_var=base_env,
        timeout_s=30,
    )