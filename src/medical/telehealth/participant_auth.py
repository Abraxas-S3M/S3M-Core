"""Telehealth visit participant resolution from server session — never request body."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException

from src.medical.patient_companion.binding import resolve_verified_binding
from src.medical.telehealth.models import VisitRecord
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass(frozen=True)
class TelehealthJoinIdentity:
    participant_identity: str
    role: str


def resolve_visit_join_identity(
    visit: VisitRecord, principal: MedxWorkflowPrincipal
) -> TelehealthJoinIdentity:
    """Map authenticated principal to LiveKit identity; fail closed for unrelated actors."""
    if principal.has_capability(MedxCapability.PATIENT_CONTRIBUTE):
        binding = resolve_verified_binding(principal)
        if binding.tenant_id != visit.tenant_id or binding.patient_id != visit.patient_id:
            raise HTTPException(status_code=403, detail="not_a_participant")
        return TelehealthJoinIdentity(participant_identity=binding.patient_id, role="patient")

    if principal.actor_id == visit.clinician_id and principal.has_capability(MedxCapability.READ):
        return TelehealthJoinIdentity(participant_identity=visit.clinician_id, role="clinician")

    if principal.has_capability(MedxCapability.REVIEW) and principal.allows_patient(visit.patient_id):
        return TelehealthJoinIdentity(participant_identity=principal.actor_id, role="clinician")

    raise HTTPException(status_code=403, detail="not_a_participant")
