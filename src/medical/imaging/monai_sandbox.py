"""MONAI bundle sandbox job contract — isolated container rehearsal; never silent clinical findings."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.medical.admission import evaluate_model_admission
from src.medical.imaging.dicomweb import load_imaging_interop_config


class MonaiSandboxAdmissionError(RuntimeError):
    """Raised when bundle model is not admitted for sandbox execution."""


@dataclass(frozen=True)
class MonaiSandboxConfig:
    default_bundle_model_id: str
    container_image: str
    isolation_profile: str = "gvisor-operator"

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "MonaiSandboxConfig":
        model_id = str(row.get("default_bundle_model_id") or "").strip()
        if not model_id:
            raise ValueError("monai_sandbox.default_bundle_model_id required")
        image = str(row.get("container_image") or "medx/monai-sandbox:synthetic")
        isolation = str(row.get("isolation_profile") or "gvisor-operator")
        return cls(
            default_bundle_model_id=model_id,
            container_image=image,
            isolation_profile=isolation,
        )


def load_monai_sandbox_config() -> MonaiSandboxConfig:
    raw = load_imaging_interop_config()
    section = raw.get("monai_sandbox") or {}
    if not isinstance(section, dict):
        raise ValueError("monai_sandbox section must be a mapping")
    return MonaiSandboxConfig.from_mapping(section)


@dataclass
class MonaiSandboxJobRequest:
    bundle_model_id: str
    study_instance_uids: Sequence[str]
    validation_mode: bool = False
    synthetic_patient_ref: str = "synthetic-imaging-cohort"

    def normalized_study_uids(self) -> List[str]:
        uids = [str(u).strip() for u in self.study_instance_uids if str(u).strip()]
        if not uids:
            raise ValueError("at least one study_instance_uid required")
        return uids


@dataclass
class MonaiSandboxJobResult:
    job_id: str
    bundle_model_id: str
    status: str
    container_image: str
    isolation_profile: str
    study_instance_uids: List[str]
    validation_mode: bool
    output_classification: str
    display_as_clinical_finding: bool
    draft_notice: str = "DRAFT — clinician review required"
    admission: Dict[str, Any] = field(default_factory=dict)
    container_started: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "bundle_model_id": self.bundle_model_id,
            "status": self.status,
            "container_image": self.container_image,
            "isolation_profile": self.isolation_profile,
            "study_instance_uids": list(self.study_instance_uids),
            "validation_mode": self.validation_mode,
            "output_classification": self.output_classification,
            "display_as_clinical_finding": self.display_as_clinical_finding,
            "draft_notice": self.draft_notice,
            "admission": dict(self.admission),
            "container_started": self.container_started,
            "human_review_required": True,
        }


def submit_monai_sandbox_job(
    request: MonaiSandboxJobRequest,
    *,
    config: Optional[MonaiSandboxConfig] = None,
    admission_check: Optional[Any] = None,
) -> MonaiSandboxJobResult:
    """
    Enqueue an isolated MONAI bundle run on synthetic studies.

    Execution remains a contract stub until operator wires gVisor/Docker — admission gate still applies.
    """
    cfg = config or load_monai_sandbox_config()
    if admission_check is not None:
        verdict = admission_check(request.bundle_model_id)
    else:
        verdict = evaluate_model_admission(request.bundle_model_id)
    if not verdict.admitted or not verdict.inference_allowed:
        raise MonaiSandboxAdmissionError(
            f"MONAI sandbox blocked for '{request.bundle_model_id}': {', '.join(verdict.reasons) or 'not_admitted'}"
        )

    uids = request.normalized_study_uids()
    # Research outputs stay out of clinician finding surfaces unless explicit validation rehearsal.
    display_finding = bool(request.validation_mode)
    classification = "validation_rehearsal" if request.validation_mode else "research_validation"

    return MonaiSandboxJobResult(
        job_id=f"monai-sbx-{uuid.uuid4().hex[:12]}",
        bundle_model_id=request.bundle_model_id,
        status="queued",
        container_image=cfg.container_image,
        isolation_profile=cfg.isolation_profile,
        study_instance_uids=uids,
        validation_mode=request.validation_mode,
        output_classification=classification,
        display_as_clinical_finding=display_finding,
        admission=verdict.to_dict() if hasattr(verdict, "to_dict") else dict(verdict),
        container_started=False,
    )


def sandbox_job_audit_payload(result: MonaiSandboxJobResult) -> Dict[str, Any]:
    return {
        "job_id": result.job_id,
        "bundle_model_id": result.bundle_model_id,
        "study_count": len(result.study_instance_uids),
        "validation_mode": result.validation_mode,
        "output_classification": result.output_classification,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
