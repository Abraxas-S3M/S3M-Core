"""Service layer for military health using platform hooks (MX-27)."""

from __future__ import annotations

from typing import Optional

from src.medical.military.authz import deny_commander_diagnosis_detail
from src.medical.military.exposure import build_signature_contribution
from src.medical.military.medical_board import commander_summary
from src.medical.military.models import (
    CommanderBoardSummary,
    ExposureEvent,
    ExposureSignatureContribution,
    MedicalBoardPacket,
    MilitaryHealthResponse,
    UnitReadinessAggregate,
)
from src.medical.military.readiness import aggregate_unit_readiness
from src.medical.military.store import MilitaryStore, get_military_store
from fastapi import HTTPException

from src.medical import platform_hooks
from src.medical.platform_hooks import append_audit, t
from src.medical.workflow.principal import MedxWorkflowPrincipal


class MilitaryService:
    def __init__(self, store: MilitaryStore | None = None) -> None:
        self._store = store or get_military_store()

    def health(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        tenant_id: str,
        consent_subject_id: str,
        patient_ref: str = "synthetic",
    ) -> MilitaryHealthResponse:
        # MX-03 tenant consent — avoid `subject_id` kw (platform hook treats it as patient_ref).
        if not platform_hooks.has_consent(
            tenant_id=tenant_id,
            subject_id=consent_subject_id,
            category="care_coordination",
            purpose="military_health",
        ):
            raise HTTPException(status_code=403, detail="consent_required:care_coordination:military_health")
        append_audit("military", "health_check", {"patient_ref": patient_ref, "actor": principal.actor_id})
        _ = t("military.health.banner", locale="en")
        return MilitaryHealthResponse()

    def exposure_signature(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str,
    ) -> ExposureSignatureContribution:
        deny_commander_diagnosis_detail(principal)
        if not principal.allows_patient(patient_ref) and principal.patient_grants:
            raise PermissionError("patient_grant_required")
        events = self._store.list_exposures(patient_ref)
        sig = build_signature_contribution(patient_ref, events)
        append_audit(
            "military",
            "exposure_signature",
            {"patient_ref": patient_ref, "protocols": [p.protocol_id for p in sig.recommended_protocols]},
        )
        return sig

    def unit_readiness(self, *, principal: MedxWorkflowPrincipal, unit_id: str) -> UnitReadinessAggregate:
        members = self._store.members_for_unit(unit_id)
        agg = aggregate_unit_readiness(unit_id, members)
        append_audit(
            "military",
            "unit_readiness_aggregate",
            {"unit_id": unit_id, "headcount": agg.headcount, "k_met": agg.k_anonymity_met},
        )
        return agg

    def commander_board_summary(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        packet_id: str,
    ) -> CommanderBoardSummary:
        packet = self._store.get_board_packet(packet_id)
        if packet is None:
            raise LookupError("packet_not_found")
        summary = commander_summary(packet)
        append_audit("military", "board_commander_summary", {"packet_id": packet_id})
        return summary

    def clinician_board_packet(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        packet_id: str,
    ) -> Optional[MedicalBoardPacket]:
        deny_commander_diagnosis_detail(principal)
        packet = self._store.get_board_packet(packet_id)
        if packet is None:
            return None
        if not principal.allows_patient(packet.patient_ref) and principal.patient_grants:
            raise PermissionError("patient_grant_required")
        append_audit("military", "board_clinician_packet", {"packet_id": packet_id})
        return packet

    def record_exposure(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str,
        event: ExposureEvent,
    ) -> ExposureEvent:
        deny_commander_diagnosis_detail(principal)
        if not principal.allows_patient(patient_ref) and principal.patient_grants:
            raise PermissionError("patient_grant_required")
        saved = self._store.register_exposure_event(patient_ref, event)
        append_audit("military", "exposure_recorded", {"patient_ref": patient_ref, "event_id": event.event_id})
        return saved


def get_military_service() -> MilitaryService:
    return MilitaryService()
