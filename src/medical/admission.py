"""Model admission gate — future MedGemma / CellGemma inference requires manifest clearance."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.flags import medx_inference_enabled
from src.medical.registry import MedxModelRegistry, load_model_manifest


@dataclass
class AdmissionVerdict:
    model_id: str
    admitted: bool
    inference_allowed: bool
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "admitted": self.admitted,
            "inference_allowed": self.inference_allowed,
            "reasons": list(self.reasons),
            "human_review_required": True,
        }


def evaluate_model_admission(
    model_id: str, registry: Optional[MedxModelRegistry] = None
) -> AdmissionVerdict:
    reg = registry or MedxModelRegistry.from_config()
    entry = reg.get(model_id)
    reasons: List[str] = []
    if entry is None:
        return AdmissionVerdict(model_id=model_id, admitted=False, inference_allowed=False, reasons=["unknown_model"])

    manifest = load_model_manifest(entry.manifest_path) if entry.manifest_path else {}
    admission = manifest.get("admission") or {}
    security = manifest.get("security") or {}

    if entry.status in {"not_acquired", "quarantine"}:
        reasons.append(f"status:{entry.status}")
    if not entry.audited:
        reasons.append("model_not_audited")
    if entry.gated_access and not admission.get("evals_passed"):
        reasons.append("gated_license_or_evals_incomplete")
    if security.get("require_signed_admission") and not str(admission.get("signature") or "").strip():
        reasons.append("missing_admission_signature")
    if security.get("require_security_scan") and not admission.get("scanner_passed"):
        reasons.append("security_scan_not_passed")
    if not medx_inference_enabled():
        reasons.append("S3M_MEDX_INFERENCE_ENABLED_false")
    lock_deny = reg.gateway_lock_deny(model_id)
    if lock_deny:
        reasons.append(lock_deny)
    elif entry.manifest_path and reg.get_locked_version(model_id) is None:
        reasons.append("model_version_not_locked")

    inference_blockers = list(reasons)
    if not entry.inference_enabled:
        inference_blockers.append("inference_disabled_in_catalog")
    if security.get("allow_model_execution") is False:
        inference_blockers.append("manifest_blocks_execution")

    admitted = bool(manifest) and entry.model_id == model_id
    inference_allowed = len(inference_blockers) == 0

    return AdmissionVerdict(
        model_id=model_id,
        admitted=admitted,
        inference_allowed=inference_allowed,
        reasons=inference_blockers,
    )


def admission_summary(registry: Optional[MedxModelRegistry] = None) -> Dict[str, Any]:
    reg = registry or MedxModelRegistry.from_config()
    verdicts = [evaluate_model_admission(e.model_id, reg).to_dict() for e in reg.entries]
    return {
        "inference_feature_flag": medx_inference_enabled(),
        "models": verdicts,
        "any_inference_allowed": any(v["inference_allowed"] for v in verdicts),
    }
