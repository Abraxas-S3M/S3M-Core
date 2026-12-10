"""Materialize PET observations from mapped derived fields — keeps unresolved rows separate."""

from __future__ import annotations

from decimal import Decimal
from typing import List, Optional
from uuid import uuid4

from src.medical.fhir.terminology.models import DerivedFieldRepresentation
from src.medical.pet.observation_models import ObservationLifecycle, VersionedNumericObservation


def observation_from_derived(
    derived: DerivedFieldRepresentation,
    *,
    source_id: str,
    received_at: str,
    source_revision_number: int = 1,
) -> Optional[VersionedNumericObservation]:
    if derived.resource_type != "Observation":
        return None
    if derived.status != "mapped":
        return None
    if derived.canonical_value is None or not derived.canonical_code or not derived.canonical_unit:
        return None
    fhir_id = derived.revision_key.split("/")[-1] if "/" in derived.revision_key else derived.revision_key
    observation_key = f"term-{derived.site_id}-{fhir_id}"
    effective_at = str(derived.detail.get("effective_at") or received_at)
    unit_conversion = derived.detail.get("unit_conversion")
    return VersionedNumericObservation(
        revision_id=f"term-{derived.derived_id}",
        observation_key=observation_key,
        patient_id=derived.patient_binding_id,
        source_id=source_id,
        source_revision_number=source_revision_number,
        loinc_code=derived.canonical_code,
        display=derived.canonical_label or derived.canonical_code,
        value=Decimal(str(derived.canonical_value)),
        unit=derived.canonical_unit,
        method_code=derived.canonical_method,
        device_id=None,
        effective_at=effective_at,
        received_at=received_at,
        lifecycle=ObservationLifecycle.FINAL,
        predecessor_revision_id=None,
        unit_conversion=unit_conversion if isinstance(unit_conversion, dict) else None,
        fhir_resource_id=fhir_id,
        meta={
            "terminology_derived_id": derived.derived_id,
            "mapping_release_id": derived.mapping_release_id,
            "original_revision_key": derived.revision_key,
            "original_code": derived.original.code,
            "original_unit": derived.original.unit,
            "mapping_rule_id": derived.rule_id,
        },
    )


def materialize_mapped_observations(
    derived_rows: List[DerivedFieldRepresentation],
    *,
    source_id: str,
    received_at: str,
) -> List[VersionedNumericObservation]:
    out: List[VersionedNumericObservation] = []
    for row in derived_rows:
        obs = observation_from_derived(row, source_id=source_id, received_at=received_at)
        if obs is not None:
            out.append(obs)
    return out