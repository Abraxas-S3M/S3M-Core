"""Visit lifecycle transitions and FHIR virtual Encounter mapping."""

from __future__ import annotations

from typing import Dict, List, Optional, Set
from uuid import uuid4

from src.medical.platform_hooks import append_audit
from src.medical.telehealth.models import (
    Participant,
    ParticipantRole,
    VisitRecord,
    VisitStatus,
    VisitType,
    utc_now_iso,
)
from src.medical.telehealth.store import TelehealthStore

# Directed lifecycle — terminal states have no outbound edges.
_ALLOWED: Dict[VisitStatus, Set[VisitStatus]] = {
    VisitStatus.REQUESTED: {VisitStatus.SCHEDULED, VisitStatus.CANCELLED},
    VisitStatus.SCHEDULED: {VisitStatus.CHECKED_IN, VisitStatus.CANCELLED, VisitStatus.NO_SHOW},
    VisitStatus.CHECKED_IN: {VisitStatus.IN_PROGRESS, VisitStatus.CANCELLED},
    VisitStatus.IN_PROGRESS: {VisitStatus.COMPLETED, VisitStatus.CANCELLED},
    VisitStatus.COMPLETED: set(),
    VisitStatus.NO_SHOW: set(),
    VisitStatus.CANCELLED: set(),
}


class VisitLifecycleError(ValueError):
    pass


def fhir_virtual_encounter(visit: VisitRecord) -> Dict[str, object]:
    """Map MEDX telehealth visit to FHIR R4 Encounter (virtual care placeholder)."""
    medium = "VR" if visit.visit_type == VisitType.VIDEO else "PH"
    if visit.visit_type in (VisitType.ASYNC_EVISIT, VisitType.ECONSULT):
        medium = "MAIL"
    return {
        "resourceType": "Encounter",
        "id": visit.visit_id,
        "status": _fhir_status(visit.status),
        "class": {
            "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
            "code": "VR",
            "display": "virtual",
        },
        "type": [
            {
                "coding": [
                    {
                        "system": "http://snomed.info/sct",
                        "code": "448337001",
                        "display": "Telemedicine consultation",
                    }
                ]
            }
        ],
        "subject": {"reference": f"Patient/{visit.patient_id}"},
        "participant": [
            {
                "type": [{"text": p.role.value}],
                "individual": {"reference": f"Practitioner/{p.participant_id}", "display": p.display_name},
            }
            for p in visit.participants
        ],
        "period": {"start": visit.scheduled_at or visit.created_at},
        "virtualService": [
            {
                "channelType": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/v3-ParticipationMode",
                            "code": medium,
                        }
                    ]
                }
            }
        ],
        "extension": [
            {
                "url": "https://medx.abraxas.local/fhir/StructureDefinition/evidence-twin-patient",
                "valueString": visit.evidence_twin_patient_id or visit.patient_id,
            }
        ],
    }


def _fhir_status(status: VisitStatus) -> str:
    mapping = {
        VisitStatus.REQUESTED: "planned",
        VisitStatus.SCHEDULED: "planned",
        VisitStatus.CHECKED_IN: "arrived",
        VisitStatus.IN_PROGRESS: "in-progress",
        VisitStatus.COMPLETED: "finished",
        VisitStatus.CANCELLED: "cancelled",
        VisitStatus.NO_SHOW: "cancelled",
    }
    return mapping.get(status, "unknown")


class VisitManager:
    def __init__(self, store: TelehealthStore) -> None:
        self._store = store

    def request_visit(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        clinician_id: str,
        visit_type: VisitType,
        evidence_twin_patient_id: Optional[str] = None,
        pet_fact_refs: Optional[List[str]] = None,
    ) -> VisitRecord:
        now = utc_now_iso()
        visit_id = f"visit-{uuid4()}"
        participants = [
            Participant(participant_id=clinician_id, role=ParticipantRole.CLINICIAN, display_name="Clinician"),
            Participant(participant_id=patient_id, role=ParticipantRole.PATIENT, display_name="Patient"),
        ]
        record = VisitRecord(
            visit_id=visit_id,
            tenant_id=tenant_id,
            patient_id=patient_id,
            clinician_id=clinician_id,
            visit_type=visit_type,
            status=VisitStatus.REQUESTED,
            evidence_twin_patient_id=evidence_twin_patient_id or patient_id,
            pet_fact_refs=list(pet_fact_refs or []),
            participants=participants,
            created_at=now,
            updated_at=now,
        )
        record.fhir_encounter = fhir_virtual_encounter(record)
        self._store.insert_visit(record)
        append_audit("telehealth", "visit_requested", {"visit_id": visit_id, "patient_id": patient_id})
        return record

    def transition(self, visit_id: str, target: VisitStatus, *, scheduled_at: Optional[str] = None) -> VisitRecord:
        visit = self._store.get_visit(visit_id)
        if visit is None:
            raise VisitLifecycleError("visit_not_found")
        allowed = _ALLOWED.get(visit.status, set())
        if target not in allowed:
            raise VisitLifecycleError(f"invalid_transition:{visit.status.value}->{target.value}")
        visit.status = target
        visit.updated_at = utc_now_iso()
        if scheduled_at:
            visit.scheduled_at = scheduled_at
        visit.fhir_encounter = fhir_virtual_encounter(visit)
        self._store.update_visit(visit)
        append_audit(
            "telehealth",
            "visit_status",
            {"visit_id": visit_id, "status": target.value},
        )
        return visit
