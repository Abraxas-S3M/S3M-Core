"""Scheduling orchestration — slots, booking, waitlist offers, reminders, and telehealth linkage."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.medical.platform_hooks import append_audit, schedule_notification, t
from src.medical.scheduling.availability import slots_for_range
from src.medical.scheduling.booking_rules import BookingRuleViolation, assert_slot_matches
from src.medical.scheduling.fhir_mapping import fhir_appointment, fhir_schedule, fhir_slot
from src.medical.scheduling.fhir_sync import (
    FhirAppointmentSyncOutbox,
    appointment_sync_payload,
    should_sync_to_fhir_backend,
)
from src.medical.scheduling.models import (
    AppointmentRecord,
    AppointmentStatus,
    AvailabilityTemplate,
    BookingRequirements,
    ScheduleRecord,
    SlotRecord,
    SlotStatus,
    VisitModality,
    WaitlistEntry,
    WaitlistStatus,
)
from src.medical.scheduling.store import SchedulingStore, get_scheduling_store, reset_scheduling_store_cache
from src.medical.scheduling.waitlist import next_waitlist_offer
from src.medical.telehealth.models import VisitType
from src.medical.telehealth.store import TelehealthStore
from src.medical.telehealth.visits import VisitManager


class DoubleBookingError(ValueError):
    pass


class SchedulingService:
    def __init__(
        self,
        store: Optional[SchedulingStore] = None,
        *,
        telehealth_store: Optional[TelehealthStore] = None,
        fhir_outbox: Optional[FhirAppointmentSyncOutbox] = None,
    ) -> None:
        self._store = store or get_scheduling_store()
        self._telehealth_store = telehealth_store
        self._fhir_outbox = fhir_outbox or FhirAppointmentSyncOutbox()

    @property
    def fhir_outbox(self) -> FhirAppointmentSyncOutbox:
        return self._fhir_outbox

    def create_schedule(self, schedule: ScheduleRecord) -> ScheduleRecord:
        self._store.save_schedule(schedule)
        append_audit(
            "scheduling",
            "schedule_created",
            {"schedule_id": schedule.schedule_id, "practitioner_id": schedule.practitioner_id},
        )
        return schedule

    def register_template(self, template: AvailabilityTemplate) -> AvailabilityTemplate:
        if self._store.get_schedule(template.schedule_id) is None:
            raise LookupError("schedule_not_found")
        self._store.save_template(template)
        append_audit(
            "scheduling",
            "availability_template_saved",
            {"template_id": template.template_id, "schedule_id": template.schedule_id},
        )
        return template

    def materialize_slots(
        self,
        schedule_id: str,
        *,
        range_start: date,
        range_end: date,
    ) -> Dict[str, Any]:
        templates = self._store.list_templates(schedule_id)
        if not templates:
            raise LookupError("templates_not_found")
        slots = slots_for_range(templates, range_start=range_start, range_end=range_end)
        inserted = self._store.upsert_slots(slots)
        append_audit(
            "scheduling",
            "slots_materialized",
            {"schedule_id": schedule_id, "generated": len(slots), "inserted": inserted},
        )
        return {"schedule_id": schedule_id, "generated": len(slots), "inserted": inserted}

    def list_available_slots(
        self,
        schedule_id: str,
        requirements: BookingRequirements,
        *,
        start_after: str = "",
    ) -> List[SlotRecord]:
        slots = self._store.list_free_slots(schedule_id, start_after=start_after)
        return [s for s in slots if self._slot_ok(s, requirements)]

    def _slot_ok(self, slot: SlotRecord, requirements: BookingRequirements) -> bool:
        try:
            assert_slot_matches(slot, requirements)
            return True
        except BookingRuleViolation:
            return False

    def book_appointment(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        slot_id: str,
        requirements: BookingRequirements,
        waitlist_entry_id: Optional[str] = None,
    ) -> AppointmentRecord:
        schedule: Optional[ScheduleRecord] = None
        with self._store._conn() as conn:  # noqa: SLF001 — booking transaction
            slot = self._store.get_slot_for_update(conn, slot_id)
            if slot is None:
                raise LookupError("slot_not_found")
            schedule = self._store.get_schedule(slot.schedule_id)
            if schedule is None:
                raise LookupError("schedule_not_found")
            if slot.status not in (SlotStatus.FREE, SlotStatus.HELD):
                raise DoubleBookingError("slot_not_available")
            if slot.status == SlotStatus.HELD and not waitlist_entry_id:
                raise DoubleBookingError("slot_held_for_waitlist")
            assert_slot_matches(slot, requirements)

            appointment_id = f"appt-{uuid4().hex[:12]}"
            slot.status = SlotStatus.BUSY
            slot.appointment_id = appointment_id
            self._store.update_slot(conn, slot)

            appointment = AppointmentRecord(
                appointment_id=appointment_id,
                tenant_id=tenant_id,
                patient_id=patient_id,
                practitioner_id=schedule.practitioner_id,
                schedule_id=slot.schedule_id,
                slot_id=slot.slot_id,
                status=AppointmentStatus.BOOKED,
                start=slot.start,
                end=slot.end,
                timezone=slot.timezone,
                visit_type=requirements.visit_type,
                modality=requirements.modality,
                language=requirements.language,
                interpreter_needed=requirements.interpreter_needed,
                waitlist_entry_id=waitlist_entry_id,
            )
            appointment.fhir_appointment = fhir_appointment(appointment)
            self._store.save_appointment(conn, appointment)

        if appointment.modality == VisitModality.VIRTUAL:
            appointment = self._attach_telehealth_visit(appointment)

        appointment = self._schedule_reminders(appointment)
        self._maybe_enqueue_fhir_sync(appointment, slot, schedule)
        if waitlist_entry_id:
            self._mark_waitlist_fulfilled(waitlist_entry_id, appointment)
        append_audit(
            "scheduling",
            "appointment_booked",
            {"appointment_id": appointment.appointment_id, "patient_id": patient_id, "slot_id": slot_id},
        )
        _ = t("booking.confirmed", locale=requirements.language, domain="scheduling")
        return appointment

    def _attach_telehealth_visit(self, appointment: AppointmentRecord) -> AppointmentRecord:
        store = self._telehealth_store
        if store is None:
            import os

            from src.medical.telehealth.store import resolve_telehealth_db_path

            path = (os.environ.get("S3M_MEDX_TELEHEALTH_DB") or "").strip() or resolve_telehealth_db_path()
            store = TelehealthStore(path)
        visits = VisitManager(store)
        from src.medical.telehealth.models import VisitStatus

        record = visits.request_visit(
            tenant_id=appointment.tenant_id,
            patient_id=appointment.patient_id,
            clinician_id=appointment.practitioner_id,
            visit_type=VisitType.VIDEO,
        )
        scheduled = visits.transition(
            record.visit_id,
            VisitStatus.SCHEDULED,
            scheduled_at=appointment.start,
        )
        appointment.telehealth_visit_id = scheduled.visit_id
        appointment.fhir_appointment.setdefault("extension", []).append(
            {
                "url": "https://medx.abraxas.local/fhir/StructureDefinition/telehealth-visit-id",
                "valueString": scheduled.visit_id,
            }
        )
        self._store.update_appointment(appointment)
        append_audit(
            "scheduling",
            "telehealth_visit_linked",
            {"appointment_id": appointment.appointment_id, "telehealth_visit_id": scheduled.visit_id},
        )
        return appointment

    def _schedule_reminders(self, appointment: AppointmentRecord) -> AppointmentRecord:
        reminder_at = (
            datetime.fromisoformat(appointment.start.replace("Z", "+00:00"))
            - timedelta(hours=24)
        ).isoformat()
        ref = schedule_notification(
            patient_id=appointment.patient_id,
            reminder_kind="appointment",
            template_key="appointment_visit",
            fire_at=reminder_at,
            timezone=appointment.timezone,
            channels=["in_app"],
            language=appointment.language,
            linked_resource={
                "type": "Appointment",
                "id": appointment.appointment_id,
            },
            domain="scheduling",
        )
        appointment.reminder_rule_id = getattr(ref, "rule_id", None)
        self._store.update_appointment(appointment)
        return appointment

    def _maybe_enqueue_fhir_sync(
        self,
        appointment: AppointmentRecord,
        slot: SlotRecord,
        schedule: Optional[ScheduleRecord],
    ) -> None:
        if not should_sync_to_fhir_backend() or schedule is None:
            return
        bundle = appointment_sync_payload(
            appointment_resource=appointment.fhir_appointment,
            slot_resource=fhir_slot(slot),
            schedule_resource=fhir_schedule(schedule),
        )
        sync_id = self._fhir_outbox.enqueue(bundle)
        append_audit(
            "scheduling",
            "fhir_appointment_staged",
            {"appointment_id": appointment.appointment_id, "sync_id": sync_id},
        )

    def cancel_appointment(self, appointment_id: str) -> Dict[str, Any]:
        appointment = self._store.get_appointment(appointment_id)
        if appointment is None:
            raise LookupError("appointment_not_found")
        if appointment.status == AppointmentStatus.CANCELLED:
            return {"appointment": appointment.model_dump(), "waitlist_offer": None}

        with self._store._conn() as conn:  # noqa: SLF001
            slot = self._store.get_slot_for_update(conn, appointment.slot_id)
            if slot is not None:
                slot.status = SlotStatus.FREE
                slot.appointment_id = None
                self._store.update_slot(conn, slot)
            appointment.status = AppointmentStatus.CANCELLED
            appointment.fhir_appointment = fhir_appointment(appointment)
            self._store.update_appointment_conn(conn, appointment)

        waitlist_offer = None
        if slot is not None:
            waitlist_offer = self._offer_slot_to_waitlist(slot)

        if appointment.telehealth_visit_id:
            self._cancel_telehealth(appointment.telehealth_visit_id)

        append_audit(
            "scheduling",
            "appointment_cancelled",
            {"appointment_id": appointment_id, "waitlist_offer": bool(waitlist_offer)},
        )
        return {
            "appointment": appointment.model_dump(),
            "waitlist_offer": waitlist_offer.model_dump() if waitlist_offer else None,
        }

    def _cancel_telehealth(self, visit_id: str) -> None:
        try:
            from src.medical.telehealth.models import VisitStatus

            if self._telehealth_store is not None:
                VisitManager(self._telehealth_store).transition(visit_id, VisitStatus.CANCELLED)
                return
            from src.medical.telehealth.service import get_telehealth_service

            get_telehealth_service()._visits.transition(visit_id, VisitStatus.CANCELLED)  # noqa: SLF001
        except Exception:  # noqa: BLE001 — telehealth optional in unit tests
            append_audit("scheduling", "telehealth_cancel_skipped", {"visit_id": visit_id})

    def join_waitlist(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        schedule_id: str,
        requirements: BookingRequirements,
    ) -> WaitlistEntry:
        schedule = self._store.get_schedule(schedule_id)
        if schedule is None:
            raise LookupError("schedule_not_found")
        position = self._store.next_waitlist_position(schedule_id)
        entry = WaitlistEntry(
            entry_id=f"wl-{uuid4().hex[:12]}",
            tenant_id=tenant_id,
            patient_id=patient_id,
            schedule_id=schedule_id,
            practitioner_id=schedule.practitioner_id,
            requirements=requirements,
            position=position,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._store.save_waitlist(entry)
        append_audit(
            "scheduling",
            "waitlist_joined",
            {"entry_id": entry.entry_id, "patient_id": patient_id, "position": position},
        )
        return entry

    def _offer_slot_to_waitlist(self, slot: SlotRecord) -> Optional[WaitlistEntry]:
        entries = self._store.list_waitlist(slot.schedule_id)
        entry = next_waitlist_offer(entries, schedule_id=slot.schedule_id, slot=slot)
        if entry is None:
            return None
        entry.status = WaitlistStatus.OFFERED
        entry.offered_slot_id = slot.slot_id
        slot.status = SlotStatus.HELD
        self._store.save_waitlist(entry)
        with self._store._conn() as conn:  # noqa: SLF001
            self._store.update_slot(conn, slot)
        append_audit(
            "scheduling",
            "waitlist_slot_offered",
            {"entry_id": entry.entry_id, "slot_id": slot.slot_id},
        )
        _ = t("waitlist.offer", locale=entry.requirements.language, domain="scheduling")
        return entry

    def accept_waitlist_offer(self, entry_id: str) -> AppointmentRecord:
        entry = self._find_waitlist_entry(entry_id)
        if entry is None or entry.status != WaitlistStatus.OFFERED or not entry.offered_slot_id:
            raise LookupError("waitlist_offer_not_found")
        return self.book_appointment(
            tenant_id=entry.tenant_id,
            patient_id=entry.patient_id,
            slot_id=entry.offered_slot_id,
            requirements=entry.requirements,
            waitlist_entry_id=entry.entry_id,
        )

    def _find_waitlist_entry(self, entry_id: str) -> Optional[WaitlistEntry]:
        # Load by scanning schedule waitlists (synthetic scale).
        with self._store._conn() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT payload_json FROM waitlist_row WHERE entry_id = ?", (entry_id,)
            ).fetchone()
        if row is None:
            return None
        return WaitlistEntry.model_validate_json(str(row["payload_json"]))

    def _mark_waitlist_fulfilled(self, entry_id: str, appointment: AppointmentRecord) -> None:
        entry = self._find_waitlist_entry(entry_id)
        if entry is None:
            return
        entry.status = WaitlistStatus.FULFILLED
        entry.offered_appointment_id = appointment.appointment_id
        self._store.save_waitlist(entry)

    def slot_start_in_timezone(self, slot: SlotRecord) -> datetime:
        return datetime.fromisoformat(slot.start.replace("Z", "+00:00")).astimezone(
            ZoneInfo(slot.timezone)
        )


@lru_cache(maxsize=1)
def get_scheduling_service() -> SchedulingService:
    return SchedulingService()


def reset_scheduling_service_cache() -> None:
    get_scheduling_service.cache_clear()
    reset_scheduling_store_cache()
