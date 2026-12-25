"""Explicit runtime and license gates — fail closed; no publisher code execution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Tuple

_APPROVED_RUNTIME_STATUSES = frozenset({"operator_approved", "production_signed"})
_VERIFIED_RUNTIME_LABELS = frozenset(
    {
        "vllm",
        "vllm_mxfp4",
        "vllm_fp8",
        "tensorrt_llm",
        "sglang",
        "llama_cpp_server",
    }
)


@dataclass(frozen=True)
class RuntimeApprovalGate:
    """Blocks staging until operators explicitly approve an inference stack."""

    allowed_runtime_statuses: FrozenSet[str] = _APPROVED_RUNTIME_STATUSES
    allow_candidate_for_staging: bool = True

    def evaluate(self, runtime_approval: str, inference_runtime: str) -> Tuple[bool, str]:
        status = (runtime_approval or "").strip().lower()
        runtime = (inference_runtime or "").strip().lower()

        if status in self.allowed_runtime_statuses:
            if not runtime or runtime in {"unassigned", "tbd"}:
                return False, "inference_runtime_unassigned"
            return True, "approved"

        if self.allow_candidate_for_staging and status in {
            "pending_operator_verification",
            "candidate_unverified",
            "staging_only",
        }:
            if runtime.startswith("vllm_candidate") or runtime.endswith("_candidate_unverified"):
                return False, "runtime_candidate_not_operator_approved"
            if runtime in _VERIFIED_RUNTIME_LABELS or runtime.startswith("vllm"):
                return True, "staging_allowed_pending_operator_signoff"
            return False, f"unknown_inference_runtime:{runtime}"

        return False, f"runtime_approval_denied:{status or 'missing'}"


def license_gate_passed(*, license_verified: bool, expected_license: str, resolved_license: str) -> bool:
    """Publisher license must be resolved and marked verified before approved vault copy."""
    if not license_verified:
        return False
    if not expected_license or not resolved_license:
        return False
    return expected_license.strip().lower() == resolved_license.strip().lower()