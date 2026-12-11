"""Precision engine UI service — audit on release; no clinical decisions (MX-22)."""

from __future__ import annotations

from src.medical.platform_hooks import append_audit
from src.medical.precision import engine_port
from src.medical.precision.ui_models import ClinicianPrecisionView, PatientPrecisionView, TreatmentRouteRow
from src.medical.precision.ui_store import get_precision_ui_store
from src.medical.workflow.principal import MedxWorkflowPrincipal


class PrecisionUiService:
    def clinician_view(self, case_id: str) -> ClinicianPrecisionView:
        return engine_port.clinician_view(case_id)

    def route_dimensions(self, case_id: str, route_id: str) -> TreatmentRouteRow:
        return engine_port.route_dimensions(case_id, route_id)

    def patient_view(self, case_id: str, locale: str) -> PatientPrecisionView:
        released = get_precision_ui_store().is_patient_released(case_id)
        return engine_port.patient_view(case_id, locale, released=released)

    def approve_patient_release(self, *, case_id: str, principal: MedxWorkflowPrincipal) -> PatientPrecisionView:
        get_precision_ui_store().approve_patient_release(case_id=case_id, actor_id=principal.actor_id)
        append_audit(
            "precision_ui",
            "patient_summary_released",
            {"case_id": case_id, "actor_id": principal.actor_id},
        )
        return engine_port.patient_view(case_id, "en", released=True)


_SERVICE: PrecisionUiService | None = None


def get_precision_ui_service() -> PrecisionUiService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = PrecisionUiService()
    return _SERVICE


def reset_precision_ui_service_cache() -> None:
    global _SERVICE
    _SERVICE = None
