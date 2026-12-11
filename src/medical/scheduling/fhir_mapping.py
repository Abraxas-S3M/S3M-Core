"""Map internal scheduling records to FHIR R4 Schedule, Slot, and Appointment resources."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.scheduling.models import (
    AppointmentRecord,
    AppointmentStatus,
    ScheduleRecord,
    SlotRecord,
    SlotStatus,
)


def fhir_schedule(schedule: ScheduleRecord) -> Dict[str, Any]:
    return {
        "resourceType": "Schedule",
        "id": schedule.schedule_id,
        "active": schedule.active,
        "serviceCategory": [{"text": schedule.service_category}],
        "actor": [{"reference": f"{schedule.actor_type}/{schedule.practitioner_id}"}],
        "planningHorizon": {
            "start": schedule.timezone,
        },
    }


def fhir_slot(slot: SlotRecord) -> Dict[str, Any]:
    status_map = {
        SlotStatus.FREE: "free",
        SlotStatus.HELD: "busy-tentative",
        SlotStatus.BUSY: "busy",
        SlotStatus.UNAVAILABLE: "busy-unavailable",
    }
    return {
        "resourceType": "Slot",
        "id": slot.slot_id,
        "schedule": {"reference": f"Schedule/{slot.schedule_id}"},
        "status": status_map.get(slot.status, "free"),
        "start": slot.start,
        "end": slot.end,
        "comment": slot.timezone,
    }


def fhir_appointment(appointment: AppointmentRecord) -> Dict[str, Any]:
    status_map = {
        AppointmentStatus.PROPOSED: "proposed",
        AppointmentStatus.PENDING: "pending",
        AppointmentStatus.BOOKED: "booked",
        AppointmentStatus.ARRIVED: "arrived",
        AppointmentStatus.CANCELLED: "cancelled",
        AppointmentStatus.FULFILLED: "fulfilled",
        AppointmentStatus.WAITLIST_OFFERED: "pending",
    }
    medium = "VR" if appointment.modality.value == "virtual" else "PHYS"
    return {
        "resourceType": "Appointment",
        "id": appointment.appointment_id,
        "status": status_map.get(appointment.status, "proposed"),
        "serviceType": [{"text": appointment.visit_type.value}],
        "specialty": [{"text": appointment.language}],
        "appointmentType": {"text": appointment.modality.value},
        "start": appointment.start,
        "end": appointment.end,
        "participant": [
            {
                "actor": {"reference": f"Patient/{appointment.patient_id}"},
                "status": "accepted",
            },
            {
                "actor": {"reference": f"Practitioner/{appointment.practitioner_id}"},
                "status": "accepted",
            },
        ],
        "slot": [{"reference": f"Slot/{appointment.slot_id}"}],
        "comment": "DRAFT — clinician review required",
        "extension": [
            {
                "url": "https://medx.abraxas.local/fhir/StructureDefinition/appointment-modality",
                "valueCode": medium,
            },
            {
                "url": "https://medx.abraxas.local/fhir/StructureDefinition/interpreter-needed",
                "valueBoolean": appointment.interpreter_needed,
            },
        ],
    }
