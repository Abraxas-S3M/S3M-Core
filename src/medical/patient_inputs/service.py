"""Patient inputs service — provenance, PET timeline merge, care-team PRO routing (MX-09)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.patient_inputs import lifestyle, nutrition, pro, supplements
from src.medical.patient_inputs.constants import DRAFT_NOTICE, SOURCE_NAMESPACE
from src.medical.patient_inputs.models import (
    ClinicianPatientInputsBundle,
    LifestyleObservationRequest,
    MealLogRequest,
    PatientInputRecord,
    ProSubmissionRequest,
    SupplementScanRequest,
)
from src.medical.patient_inputs.store import PatientInputsStore
from src.medical.patient_inputs.timeline import augment_evidence_timeline, patient_input_timeline_events
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.workflow.principal import MedxWorkflowPrincipal

_OFF_PERSISTENCE_KEYS = frozenset({"_off_ephemeral_lookup", "open_food_facts_payload"})


def _strip_off_payload(body: Dict[str, Any]) -> Dict[str, Any]:
    """ODbL — Open Food Facts bodies must not be written to MEDX SQLite stores."""
    clean = dict(body)
    for key in _OFF_PERSISTENCE_KEYS:
        clean.pop(key, None)
    if (clean.get("barcode_resolution") or {}).get("strategy") == "open_food_facts_live_only":
        clean["barcode_resolution"] = {
            **clean["barcode_resolution"],
            "off_record_persisted": False,
        }
    return clean


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PatientInputsService:
    def __init__(self, store: Optional[PatientInputsStore] = None) -> None:
        self._store = store or PatientInputsStore(_default_db_path())

    @require_consent(category="patient_reported_outcome", purpose="patient_inputs_capture")
    def log_meal(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, req: MealLogRequest
    ) -> Dict[str, Any]:
        body = nutrition.build_meal_entry(req)
        off_ephemeral = body.pop("_off_ephemeral_lookup", None)
        persisted_body = _strip_off_payload(body)
        record = self._save_record(
            principal=principal,
            patient_id=req.patient_id,
            input_type="meal",
            body=persisted_body,
            provenance=req.provenance,
        )
        append_audit(
            "patient_inputs",
            "meal_logged",
            {"entry_id": record.entry_id, "barcode": req.barcode, "off_persisted": False},
        )
        response = record.model_dump()
        if off_ephemeral is not None:
            response["off_ephemeral_lookup"] = off_ephemeral
        return response

    @require_consent(category="patient_reported_outcome", purpose="patient_inputs_capture")
    def log_supplement(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, req: SupplementScanRequest
    ) -> Dict[str, Any]:
        body = supplements.build_supplement_entry(req)
        record = self._save_record(
            principal=principal,
            patient_id=req.patient_id,
            input_type="supplement",
            body=body,
            provenance=req.provenance,
        )
        append_audit("patient_inputs", "supplement_logged", {"entry_id": record.entry_id})
        return record.model_dump()

    @require_consent(category="patient_reported_outcome", purpose="patient_inputs_capture")
    def log_lifestyle(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, req: LifestyleObservationRequest
    ) -> Dict[str, Any]:
        try:
            body = lifestyle.build_lifestyle_entry(req)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        record = self._save_record(
            principal=principal,
            patient_id=req.patient_id,
            input_type="lifestyle",
            body=body,
            provenance=req.provenance,
        )
        append_audit(
            "patient_inputs",
            "lifestyle_logged",
            {"entry_id": record.entry_id, "category": req.category},
        )
        return record.model_dump()

    @require_consent(category="patient_reported_outcome", purpose="patient_inputs_capture")
    def submit_pro(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, req: ProSubmissionRequest
    ) -> Dict[str, Any]:
        body, tasks = pro.build_pro_entry(req)
        record = self._save_record(
            principal=principal,
            patient_id=req.patient_id,
            input_type="pro",
            body=body,
            provenance=req.provenance,
        )
        for task in tasks:
            self._store.save_risk_task(task)
            append_audit("patient_inputs", "pro_risk_routed_to_care_team", task.model_dump())
        append_audit(
            "patient_inputs",
            "pro_submitted",
            {"entry_id": record.entry_id, "instrument": req.instrument_key, "risk_tasks": len(tasks)},
        )
        return {
            **record.model_dump(),
            "care_team_tasks": [t.model_dump() for t in tasks],
            "draft_notice": DRAFT_NOTICE,
        }

    def list_cultural_foods(self) -> List[Dict[str, Any]]:
        _ = t("patient_inputs.nutrition.cultural_banner", locale="en")
        return nutrition.list_cultural_foods()

    def clinician_bundle(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str
    ) -> ClinicianPatientInputsBundle:
        records = self._store.list_for_patient(tenant_id=principal.tenant_id, patient_id=patient_id)
        return ClinicianPatientInputsBundle(
            patient_id=patient_id,
            patient_reported=records,
            verified_clinical_stub=[],
        )

    def evidence_timeline_for_patient(
        self, *, tenant_id: str, patient_id: str, base_timeline: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        records = self._store.list_for_patient(tenant_id=tenant_id, patient_id=patient_id)
        base = base_timeline if base_timeline is not None else []
        return augment_evidence_timeline(base, records=records)

    def timeline_events_only(self, *, tenant_id: str, patient_id: str) -> List[Dict[str, Any]]:
        records = self._store.list_for_patient(tenant_id=tenant_id, patient_id=patient_id)
        return patient_input_timeline_events(records)

    def _save_record(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        input_type: str,
        body: Dict[str, Any],
        provenance: Any,
    ) -> PatientInputRecord:
        if principal.tenant_id is None:
            raise HTTPException(status_code=400, detail="tenant_required")
        entry_id = str(body.get("entry_id") or "")
        record = PatientInputRecord(
            entry_id=entry_id,
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            input_type=input_type,
            provenance=provenance,
            body=body,
            created_at=_now_iso(),
        )
        self._store.save_entry(record)
        append_audit(
            SOURCE_NAMESPACE,
            f"{input_type}_stored",
            {"entry_id": entry_id, "verified": provenance.verified},
        )
        return record


def _default_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_PATIENT_INPUTS_DB") or "").strip()
    if override:
        return override
    return "data/medical/patient_inputs/patient_inputs.sqlite3"


@lru_cache(maxsize=1)
def get_patient_inputs_service() -> PatientInputsService:
    path = _default_db_path()
    store = PatientInputsStore(":memory:" if path == ":memory:" else path)
    return PatientInputsService(store=store)


def reset_patient_inputs_service_cache() -> None:
    if hasattr(get_patient_inputs_service, "cache_clear"):
        get_patient_inputs_service.cache_clear()
