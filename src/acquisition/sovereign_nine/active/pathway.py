"""Acquisition-to-active pathway — quarantine preservation through runtime staging."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Sequence

from src.acquisition.sovereign_nine.admission_states import AcquisitionAdmissionState
from src.acquisition.sovereign_nine.active.gates import RuntimeApprovalGate
from src.acquisition.sovereign_nine.active.registry import ActiveModelRecord


class AcquisitionPathwayStage(str, Enum):
    """Ordered staging tiers; distinct from Project Tigon quarantine program."""

    QUARANTINE_ORIGINAL = "quarantine_original"
    INTEGRITY_VERIFIED = "integrity_verified"
    SECURITY_APPROVED = "security_approved"
    APPROVED_VAULT = "approved_vault"
    RUNTIME_STAGED = "runtime_staged"
    INFERENCE_READY = "inference_ready"


_ACQUISITION_TO_PATHWAY = {
    AcquisitionAdmissionState.READY_FOR_ACQUISITION: AcquisitionPathwayStage.QUARANTINE_ORIGINAL,
    AcquisitionAdmissionState.TRANSFER_IN_PROGRESS: AcquisitionPathwayStage.QUARANTINE_ORIGINAL,
    AcquisitionAdmissionState.TRANSFER_COMPLETE: AcquisitionPathwayStage.QUARANTINE_ORIGINAL,
    AcquisitionAdmissionState.INTEGRITY_VERIFIED: AcquisitionPathwayStage.INTEGRITY_VERIFIED,
    AcquisitionAdmissionState.SECURITY_APPROVED: AcquisitionPathwayStage.SECURITY_APPROVED,
    AcquisitionAdmissionState.READY_FOR_INFERENCE: AcquisitionPathwayStage.INFERENCE_READY,
    AcquisitionAdmissionState.BLOCKED: AcquisitionPathwayStage.QUARANTINE_ORIGINAL,
}

_PATHWAY_ORDER = [
    AcquisitionPathwayStage.QUARANTINE_ORIGINAL,
    AcquisitionPathwayStage.INTEGRITY_VERIFIED,
    AcquisitionPathwayStage.SECURITY_APPROVED,
    AcquisitionPathwayStage.APPROVED_VAULT,
    AcquisitionPathwayStage.RUNTIME_STAGED,
    AcquisitionPathwayStage.INFERENCE_READY,
]


@dataclass(frozen=True)
class PathwayReadiness:
    model_id: str
    current_stage: AcquisitionPathwayStage
    target_stage: AcquisitionPathwayStage
    ready: bool
    blockers: List[str]

    def to_dict(self) -> dict:
        return {
            "model_id": self.model_id,
            "current_stage": self.current_stage.value,
            "target_stage": self.target_stage.value,
            "ready": self.ready,
            "blockers": list(self.blockers),
        }


def acquisition_stage(record: ActiveModelRecord) -> AcquisitionPathwayStage:
    return _ACQUISITION_TO_PATHWAY.get(
        record.acquisition_state,
        AcquisitionPathwayStage.QUARANTINE_ORIGINAL,
    )


def _stage_index(stage: AcquisitionPathwayStage) -> int:
    return _PATHWAY_ORDER.index(stage)


def evaluate_pathway_readiness(
    record: ActiveModelRecord,
    *,
    target: AcquisitionPathwayStage = AcquisitionPathwayStage.RUNTIME_STAGED,
    runtime_gate: Optional[RuntimeApprovalGate] = None,
    require_license: bool = True,
) -> PathwayReadiness:
    """Fail-closed readiness for promotion toward active inference (no GPU execution)."""
    gate = runtime_gate or RuntimeApprovalGate()
    current = acquisition_stage(record)
    blockers: List[str] = []

    if record.integrity_status not in {"verified", "metadata_only"} and _stage_index(target) >= _stage_index(
        AcquisitionPathwayStage.INTEGRITY_VERIFIED
    ):
        blockers.append("integrity_not_verified")

    if record.security_approval_status != "approved" and _stage_index(target) >= _stage_index(
        AcquisitionPathwayStage.SECURITY_APPROVED
    ):
        if record.security_approval_status == "quarantine":
            blockers.append("security_still_quarantine")
        else:
            blockers.append(f"security_status:{record.security_approval_status}")

    if require_license and not record.license_verified and _stage_index(target) >= _stage_index(
        AcquisitionPathwayStage.APPROVED_VAULT
    ):
        blockers.append("license_not_verified")

    runtime_ok, runtime_reason = gate.evaluate(record.runtime_approval, record.inference_runtime)
    if not runtime_ok and _stage_index(target) >= _stage_index(AcquisitionPathwayStage.RUNTIME_STAGED):
        blockers.append(runtime_reason)

    if _stage_index(current) < _stage_index(target):
        blockers.append(f"acquisition_state_behind:{record.acquisition_state.value}")

    if not record.engine_id and _stage_index(target) >= _stage_index(AcquisitionPathwayStage.RUNTIME_STAGED):
        blockers.append("engine_id_unassigned")

    return PathwayReadiness(
        model_id=record.model_id,
        current_stage=current,
        target_stage=target,
        ready=len(blockers) == 0,
        blockers=blockers,
    )


def pathway_report(models: Sequence[ActiveModelRecord]) -> List[dict]:
    return [evaluate_pathway_readiness(m).to_dict() for m in models]