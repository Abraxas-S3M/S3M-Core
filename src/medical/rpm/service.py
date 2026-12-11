"""RPM façade — device ingest, workbench panel payloads, billing summaries."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional

from src.medical.follow_up.service import build_follow_up_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.rpm.billing_log import summarize_patient_period
from src.medical.rpm.config import get_rpm_billing_rules, get_rpm_thresholds
from src.medical.rpm.devices import (
    AdapterKind,
    RegisteredDevice,
    adapter_for,
    validate_device_registration,
)
from src.medical.rpm.programs import RpmProgramCoordinator
from src.medical.rpm.store import RpmStore, clear_rpm_store_cache, get_rpm_store


class RpmService:
    def __init__(self, *, store: Optional[RpmStore] = None, wire_follow_up: bool = True) -> None:
        self._store = store or get_rpm_store()
        router: Optional[FollowUpWorkflowRouter] = None
        if wire_follow_up:
            router = FollowUpWorkflowRouter(build_follow_up_service())
        self._programs = RpmProgramCoordinator(store=self._store, follow_up_router=router)

    def register_device(
        self,
        *,
        patient_id: str,
        manufacturer: str,
        model: str,
        serial_number: str,
    ) -> Dict[str, Any]:
        validate_device_registration(manufacturer=manufacturer, model=model, serial_number=serial_number)
        device_id = f"rpm-dev-{uuid.uuid4().hex[:12]}"
        device = RegisteredDevice(
            device_id=device_id,
            patient_id=patient_id,
            manufacturer=manufacturer.strip(),
            model=model.strip(),
            serial_number=serial_number.strip(),
        )
        self._store.upsert_device(device)
        self._store.append_audit(
            domain="rpm",
            event_type="device_registered",
            payload={"device_id": device_id, "patient_id": patient_id},
        )
        return device.to_fhir_device()

    def ingest_adapter_payload(
        self,
        *,
        patient_id: str,
        device_id: str,
        adapter_kind: AdapterKind,
        payload: Mapping[str, Any],
        owner_actor_id: str = "care-team-coordinator",
    ) -> Dict[str, Any]:
        adapter = adapter_for(adapter_kind)
        readings = adapter.normalize(payload, patient_id=patient_id, device_id=device_id)
        programs_touched: List[str] = []
        thresholds = get_rpm_thresholds()
        for reading in readings:
            self._store.insert_reading(reading)
            prog = thresholds.program_for_loinc(reading.loinc)
            if prog and prog.program_key not in programs_touched:
                programs_touched.append(prog.program_key)

        evaluations = []
        for program_key in programs_touched:
            self._programs.enroll(patient_id=patient_id, program_key=program_key, owner_actor_id=owner_actor_id)
            evaluations.append(
                self._programs.evaluate_patient_program(
                    patient_id=patient_id,
                    program_key=program_key,
                    owner_actor_id=owner_actor_id,
                )
            )

        self._store.append_audit(
            domain="rpm",
            event_type="readings_ingested",
            payload={
                "patient_id": patient_id,
                "device_id": device_id,
                "count": len(readings),
                "adapter": adapter_kind.value,
            },
        )
        return {
            "ingested": len(readings),
            "evaluations": evaluations,
            "draft_label": "DRAFT — clinician review required",
        }

    def workbench_panel(self, *, patient_id: str, owner_actor_id: str = "care-team-coordinator") -> Dict[str, Any]:
        thresholds = get_rpm_thresholds()
        enrollments = self._store.list_enrollments(patient_id)
        if not enrollments:
            for key in thresholds.programs:
                self._programs.enroll(patient_id=patient_id, program_key=key, owner_actor_id=owner_actor_id)

        programs = []
        for key in thresholds.programs:
            programs.append(
                self._programs.evaluate_patient_program(
                    patient_id=patient_id,
                    program_key=key,
                    owner_actor_id=owner_actor_id,
                )
            )
        alerts = self._store.list_alerts(patient_id=patient_id)
        billing = summarize_patient_period(
            patient_id=patient_id,
            effective_timestamps=self._store.effective_timestamps(patient_id=patient_id),
            management_minutes_by_month=self._store.management_minutes_by_month(patient_id),
            rules=get_rpm_billing_rules(),
        )
        return {
            "patient_id": patient_id,
            "programs": programs,
            "alerts": alerts,
            "billing_periods": [b.__dict__ for b in billing],
            "draft_label": "DRAFT — clinician review required",
        }

    def companion_devices(self, *, patient_id: str) -> Dict[str, Any]:
        return {
            "patient_id": patient_id,
            "devices": self._store.list_devices(patient_id),
            "enrollments": self._store.list_enrollments(patient_id),
            "draft_label": "DRAFT — clinician review required",
        }

    def record_management_time(
        self, *, patient_id: str, minutes: int, actor_id: str, recorded_at: str, note: str = ""
    ) -> Dict[str, Any]:
        entry_id = self._store.record_management_minutes(
            patient_id=patient_id, minutes=minutes, actor_id=actor_id, recorded_at=recorded_at, note=note
        )
        self._store.append_audit(
            domain="rpm",
            event_type="management_minutes",
            payload={"entry_id": entry_id, "patient_id": patient_id, "minutes": minutes},
        )
        return {"entry_id": entry_id}

    def billing_summary(self, *, patient_id: str) -> Dict[str, Any]:
        summaries = summarize_patient_period(
            patient_id=patient_id,
            effective_timestamps=self._store.effective_timestamps(patient_id=patient_id),
            management_minutes_by_month=self._store.management_minutes_by_month(patient_id),
            rules=get_rpm_billing_rules(),
        )
        return {
            "patient_id": patient_id,
            "periods": [s.__dict__ for s in summaries],
            "draft_label": "DRAFT — clinician review required",
        }

    def snooze(
        self,
        *,
        patient_id: str,
        program_key: str,
        hours: int,
        reason: str,
        actor_id: str,
    ) -> Dict[str, Any]:
        return self._programs.snooze_alerts(
            patient_id=patient_id,
            program_key=program_key,
            hours=hours,
            reason=reason,
            actor_id=actor_id,
        )


def build_rpm_service(
    *,
    rpm_db_path: str = ":memory:",
    follow_up_db_path: str = ":memory:",
    wire_follow_up: bool = True,
) -> RpmService:
    store = RpmStore(db_path=rpm_db_path)
    router: Optional[FollowUpWorkflowRouter] = None
    if wire_follow_up:
        router = FollowUpWorkflowRouter(build_follow_up_service(db_path=follow_up_db_path))
    service = RpmService(store=store, wire_follow_up=False)
    service._programs = RpmProgramCoordinator(store=store, follow_up_router=router)
    return service


@lru_cache(maxsize=1)
def get_rpm_service() -> RpmService:
    return RpmService()


def reset_rpm_service_cache() -> None:
    get_rpm_service.cache_clear()
    clear_rpm_store_cache()
