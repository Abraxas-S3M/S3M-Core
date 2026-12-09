"""FHIR R4 Observation → PET versioned numeric rows (read-only flattening)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.pet.observation_models import ObservationLifecycle, VersionedNumericObservation


def _lifecycle_from_status(status: str) -> ObservationLifecycle:
    normalized = (status or "").strip().lower()
    for candidate in ObservationLifecycle:
        if candidate.value == normalized:
            return candidate
    return ObservationLifecycle.FINAL


def observation_from_fhir_resource(
    resource: Dict[str, Any],
    *,
    patient_id: str,
    source_id: str,
    received_at: str,
    source_revision_number: int = 1,
    observation_key: Optional[str] = None,
) -> Optional[VersionedNumericObservation]:
    """Parse one FHIR Observation resource if it carries a numeric valueQuantity."""
    if str(resource.get("resourceType")) != "Observation":
        return None
    qty = resource.get("valueQuantity") or {}
    value_raw = qty.get("value")
    if value_raw is None:
        return None
    try:
        value = Decimal(str(value_raw))
    except (InvalidOperation, ValueError):
        return None
    coding = ((resource.get("code") or {}).get("coding") or [{}])[0]
    loinc = str(coding.get("code") or "")
    if not loinc:
        return None
    method_code = None
    method = resource.get("method") or {}
    if isinstance(method, dict):
        mc = (method.get("coding") or [{}])[0]
        method_code = mc.get("code") or mc.get("display")
    device_id = None
    dev = resource.get("device")
    if isinstance(dev, dict):
        device_id = dev.get("display") or dev.get("reference")
    fhir_id = str(resource.get("id") or "")
    key = observation_key or f"obskey-{fhir_id or uuid4().hex}"
    return VersionedNumericObservation(
        revision_id=f"rev-{fhir_id}-{source_revision_number}",
        observation_key=key,
        patient_id=patient_id,
        source_id=source_id,
        source_revision_number=source_revision_number,
        loinc_code=loinc,
        display=str(coding.get("display") or loinc),
        value=value,
        unit=str(qty.get("unit") or ""),
        method_code=str(method_code) if method_code else None,
        device_id=str(device_id) if device_id else None,
        effective_at=str(resource.get("effectiveDateTime") or resource.get("issued") or received_at),
        received_at=received_at,
        lifecycle=_lifecycle_from_status(str(resource.get("status") or "final")),
        predecessor_revision_id=None,
        fhir_resource_id=fhir_id or None,
    )


def observations_from_fhir_bundle(
    bundle: Dict[str, Any],
    *,
    patient_id: str,
    source_id: str,
    default_received_at: str,
) -> List[VersionedNumericObservation]:
    out: List[VersionedNumericObservation] = []
    for entry in bundle.get("entry") or []:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if not isinstance(res, dict):
            continue
        parsed = observation_from_fhir_resource(
            res,
            patient_id=patient_id,
            source_id=source_id,
            received_at=default_received_at,
        )
        if parsed is not None:
            out.append(parsed)
    return out