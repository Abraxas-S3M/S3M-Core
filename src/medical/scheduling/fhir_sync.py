"""Stage Appointment bundles for FHIR backend handoff when Medplum connector is live (MX-24)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

from src.medical.fhir.staging_config import connector_enabled


def appointment_sync_payload(
    *,
    appointment_resource: Mapping[str, Any],
    slot_resource: Mapping[str, Any],
    schedule_resource: Mapping[str, Any],
) -> Dict[str, Any]:
    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [
            {"resource": dict(schedule_resource)},
            {"resource": dict(slot_resource)},
            {"resource": dict(appointment_resource)},
        ],
    }


def should_sync_to_fhir_backend() -> bool:
    """Outbound sync is allowed only when staging connector admission is enabled."""
    return connector_enabled()


class FhirAppointmentSyncOutbox:
    """In-process outbox until MX-24 wires Medplum write adapter."""

    def __init__(self) -> None:
        self._entries: List[Dict[str, Any]] = []

    def enqueue(self, bundle: Mapping[str, Any]) -> str:
        entry_id = f"sync-{len(self._entries) + 1}"
        self._entries.append({"sync_id": entry_id, "bundle": json.loads(json.dumps(bundle))})
        return entry_id

    def list_pending(self) -> List[Dict[str, Any]]:
        return list(self._entries)

    def clear(self) -> None:
        self._entries.clear()
