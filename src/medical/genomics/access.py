"""Genetic-source permission checks — queue counts and summaries fail closed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass(frozen=True)
class GeneticsAccessDecision:
    allowed: bool
    reason_code: str
    detail: str

    def to_dict(self) -> dict:
        return {"allowed": self.allowed, "reason_code": self.reason_code, "detail": self.detail}


def verify_genetics_source_access(
    *,
    principal: MedxWorkflowPrincipal,
    source_id: str,
) -> GeneticsAccessDecision:
    sid = (source_id or "").strip()
    if not sid:
        return GeneticsAccessDecision(False, "missing_source", "Genetic evidence source unknown.")
    if not principal.allows_source(sid):
        return GeneticsAccessDecision(
            False,
            "genetic_source_access_revoked",
            f"Principal lacks grant for genetic source '{sid}'.",
        )
    return GeneticsAccessDecision(True, "ok", "Genetic source grant verified.")


def verify_patient_genetics_access(
    *,
    principal: MedxWorkflowPrincipal,
    patient_id: str,
) -> GeneticsAccessDecision:
    pid = (patient_id or "").strip()
    if not pid:
        return GeneticsAccessDecision(False, "missing_patient", "Patient id required.")
    if not principal.allows_patient(pid):
        return GeneticsAccessDecision(False, "patient_access_denied", "Patient access denied.")
    return GeneticsAccessDecision(True, "ok", "Patient grant verified.")


def combined_genetics_access(
    *,
    principal: MedxWorkflowPrincipal,
    patient_id: str,
    source_id: str,
) -> GeneticsAccessDecision:
    patient_dec = verify_patient_genetics_access(principal=principal, patient_id=patient_id)
    if not patient_dec.allowed:
        return patient_dec
    return verify_genetics_source_access(principal=principal, source_id=source_id)


def redact_if_denied(
    payload: dict,
    *,
    decision: GeneticsAccessDecision,
) -> dict:
    if decision.allowed:
        return payload
    return {
        "access": decision.to_dict(),
        "reviewable_unavailable": True,
        "detail_redacted": True,
        "synthetic_label": payload.get("synthetic_label"),
    }