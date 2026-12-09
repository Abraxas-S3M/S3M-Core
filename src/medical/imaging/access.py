"""Patient binding and access checks — fail closed for media, previews, and references."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    reason_code: str
    detail: str

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "reason_code": self.reason_code,
            "detail": self.detail,
        }


def verify_patient_binding(
    *,
    principal: MedxWorkflowPrincipal,
    bound_patient_id: str,
    patient_binding_verified: bool,
) -> AccessDecision:
    """Mission: block display when PACS binding disagrees with chart patient."""
    pid = (bound_patient_id or "").strip()
    if not pid:
        return AccessDecision(False, "missing_patient_binding", "No patient bound to imaging entity.")
    if not patient_binding_verified:
        return AccessDecision(
            False,
            "patient_binding_unverified",
            "Imaging entity patient binding has not been verified.",
        )
    if not principal.allows_patient(pid):
        return AccessDecision(False, "patient_access_denied", "Principal lacks grant for bound patient.")
    return AccessDecision(True, "ok", "Patient binding and access verified.")


def verify_source_access(
    *,
    principal: MedxWorkflowPrincipal,
    source_system: str,
) -> AccessDecision:
    sid = (source_system or "").strip()
    if not sid:
        return AccessDecision(False, "missing_source", "Source system unknown.")
    if not principal.allows_source(sid):
        return AccessDecision(False, "source_access_revoked", f"Access to source '{sid}' is not granted.")
    return AccessDecision(True, "ok", "Source grant present.")


def verify_imaging_entity_access(
    *,
    principal: MedxWorkflowPrincipal,
    bound_patient_id: str,
    patient_binding_verified: bool,
    source_system: str,
) -> AccessDecision:
    patient_dec = verify_patient_binding(
        principal=principal,
        bound_patient_id=bound_patient_id,
        patient_binding_verified=patient_binding_verified,
    )
    if not patient_dec.allowed:
        return patient_dec
    return verify_source_access(principal=principal, source_system=source_system)


def unavailable_state(
    *,
    entity_kind: str,
    entity_key: str,
    decision: Optional[AccessDecision] = None,
    missing_media: bool = False,
    viewer_disabled: bool = False,
) -> dict:
    """Reviewable unavailable payload — clinician sees why content cannot open."""
    reasons = []
    if decision and not decision.allowed:
        reasons.append(decision.to_dict())
    if missing_media:
        reasons.append(
            {
                "reason_code": "media_missing",
                "detail": "Referenced pixel data is not available in local synthetic store.",
            }
        )
    if viewer_disabled:
        reasons.append(
            {
                "reason_code": "external_viewer_disabled",
                "detail": "OHIF and other external viewers remain disabled; use local fixture imagery.",
            }
        )
    return {
        "available": False,
        "entity_kind": entity_kind,
        "entity_key": entity_key,
        "reviewable_unavailable": True,
        "reasons": reasons,
        "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
    }