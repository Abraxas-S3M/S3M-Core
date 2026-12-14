"""PatientMeService — binding-scoped read surfaces for the /me API."""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from fastapi import HTTPException

from src.medical.me.appointments import list_patient_appointments
from src.medical.me.models import (
    MeAppointmentsResponse,
    MeMedicationItem,
    MeMedicationsResponse,
    MePatientSummary,
    MeProfileResponse,
    MeReleasedResponse,
    WhenFilter,
)
from src.medical.me.released import build_released_response
from src.medical.me.store import PatientMeStore, get_patient_me_store
from src.medical.patient_companion.binding import resolve_verified_binding
from src.medical.patient_companion.locale import is_rtl
from src.medical.patient_companion.messaging_service import get_patient_messaging_service
from src.medical.scheduling.service import SchedulingService, get_scheduling_service
from src.medical.telehealth.store import TelehealthStore, resolve_telehealth_db_path
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.workflow.principal import MedxWorkflowPrincipal
import os


def _load_patient_row(patient_id: str) -> dict[str, str]:
    row = get_medx_workflow_connection().execute(
        "SELECT display_name, synthetic_seed FROM medx_patient WHERE patient_id=?;",
        (patient_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="patient_not_found")
    return {"display_name": str(row["display_name"]), "seed": str(row["synthetic_seed"] or "")}


def _telehealth_store() -> TelehealthStore:
    path = (os.environ.get("S3M_MEDX_TELEHEALTH_DB") or "").strip() or resolve_telehealth_db_path()
    return TelehealthStore(path)


class PatientMeService:
    def __init__(
        self,
        store: Optional[PatientMeStore] = None,
        scheduling: Optional[SchedulingService] = None,
    ) -> None:
        self._store = store or get_patient_me_store()
        self._scheduling = scheduling or get_scheduling_service()

    def profile(self, principal: MedxWorkflowPrincipal) -> MeProfileResponse:
        binding = resolve_verified_binding(principal)
        patient_row = _load_patient_row(binding.patient_id)
        language = get_patient_messaging_service().get_language_preference(binding.patient_id)
        seed_tail = binding.patient_id[-6:]
        return MeProfileResponse(
            binding_id=binding.binding_id,
            actor_id=principal.actor_id,
            tenant_id=binding.tenant_id,
            patient=MePatientSummary(
                id=binding.patient_id,
                display_name=patient_row["display_name"],
                mrn=f"MRN {seed_tail}",
                sex="U",
            ),
            language_preference=language,
            layout_direction="rtl" if is_rtl(language) else "ltr",
        )

    def appointments(self, principal: MedxWorkflowPrincipal, *, when: WhenFilter) -> MeAppointmentsResponse:
        binding = resolve_verified_binding(principal)
        items = list_patient_appointments(
            self._scheduling,
            tenant_id=binding.tenant_id,
            patient_id=binding.patient_id,
            when=when,
            telehealth_store=_telehealth_store(),
        )
        return MeAppointmentsResponse(when=when, items=items)

    def released(
        self, principal: MedxWorkflowPrincipal, *, kind: Optional[str] = None
    ) -> MeReleasedResponse:
        binding = resolve_verified_binding(principal)
        items, excluded = build_released_response(
            self._store,
            tenant_id=binding.tenant_id,
            patient_id=binding.patient_id,
            kind=kind,
        )
        return MeReleasedResponse(items=items, excluded_sources=excluded)

    def medications(self, principal: MedxWorkflowPrincipal) -> MeMedicationsResponse:
        binding = resolve_verified_binding(principal)
        lines = self._store.list_medications(tenant_id=binding.tenant_id, patient_id=binding.patient_id)
        draft_count = sum(1 for line in lines if str(line["status"]) == "draft")
        visible = [
            MeMedicationItem(
                line_id=str(line["line_id"]),
                display_name=str(line["display_name"]),
                dose_text=str(line.get("dose_text") or ""),
                status=line["status"],  # type: ignore[arg-type]
                source=line["source"],  # type: ignore[arg-type]
                is_clinical_decision=bool(line.get("is_clinical_decision")),
            )
            for line in lines
            if str(line["status"]) != "draft"
        ]
        return MeMedicationsResponse(items=visible, unreconciled_draft_count=draft_count)


@lru_cache(maxsize=1)
def get_patient_me_service() -> PatientMeService:
    return PatientMeService()


def clear_patient_me_service_cache() -> None:
    get_patient_me_service.cache_clear()  # type: ignore[attr-defined]
