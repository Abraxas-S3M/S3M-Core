"""Reproducible synthetic LOINC 4548-4 series for PET personal baseline demos."""

from __future__ import annotations

from decimal import Decimal
from typing import List

from src.medical.pet.observation_models import ObservationLifecycle, VersionedNumericObservation

_HBA1C = "4548-4"


def demo_hba1c_observation_corpus(patient_id: str) -> List[VersionedNumericObservation]:
    """
    Longitudinal HbA1c with correction, late result, duplicate feed, withdrawal, and device change.
    Designed for deterministic baseline regression — not clinical truth.
    """
    rows: List[VersionedNumericObservation] = []

    def add(
        *,
        key: str,
        rev: int,
        source: str,
        effective: str,
        received: str,
        value: str,
        lifecycle: ObservationLifecycle = ObservationLifecycle.FINAL,
        method: str | None = "hba1c-hplc",
        device: str | None = "device-lab-a",
        predecessor: str | None = None,
    ) -> None:
        rows.append(
            VersionedNumericObservation(
                revision_id=f"{key}-r{rev}",
                observation_key=key,
                patient_id=patient_id,
                source_id=source,
                source_revision_number=rev,
                loinc_code=_HBA1C,
                display="Hemoglobin A1c/Hemoglobin.total in Blood",
                value=Decimal(value),
                unit="%",
                method_code=method,
                device_id=device,
                effective_at=effective,
                received_at=received,
                lifecycle=lifecycle,
                predecessor_revision_id=predecessor,
                fhir_resource_id=key,
            )
        )

    # Adequate coverage — primary lab feed
    add(key="hba1c-2023-01", rev=1, source="medplum-lab", effective="2023-01-15T10:00:00+00:00", received="2023-01-16T08:00:00+00:00", value="6.4")
    add(key="hba1c-2023-04", rev=1, source="medplum-lab", effective="2023-04-10T10:00:00+00:00", received="2023-04-11T09:00:00+00:00", value="6.7")
    add(key="hba1c-2023-07", rev=1, source="medplum-lab", effective="2023-07-08T10:00:00+00:00", received="2023-07-09T10:00:00+00:00", value="7.2")
    add(key="hba1c-2023-10", rev=1, source="medplum-lab", effective="2023-10-05T10:00:00+00:00", received="2023-10-06T11:00:00+00:00", value="6.9")
    add(key="hba1c-2024-01", rev=1, source="medplum-lab", effective="2024-01-12T10:00:00+00:00", received="2024-01-13T12:00:00+00:00", value="6.8")

    # Corrected value for 2023-07 (7.2 → 6.8) — revision 2
    add(
        key="hba1c-2023-07",
        rev=2,
        source="medplum-lab",
        effective="2023-07-08T10:00:00+00:00",
        received="2024-02-01T14:00:00+00:00",
        value="6.8",
        lifecycle=ObservationLifecycle.CORRECTED,
        predecessor="hba1c-2023-07-r1",
    )

    # Late-arriving May 2023 result (received after initial checkpoint narrative)
    add(key="hba1c-2023-05", rev=1, source="medplum-lab", effective="2023-05-12T10:00:00+00:00", received="2024-02-15T09:00:00+00:00", value="6.5")

    # Duplicate cross-feed for April 2023 (same value, should reconcile out)
    add(key="hba1c-2023-04-dup", rev=1, source="hospital-feed-b", effective="2023-04-10T11:30:00+00:00", received="2023-04-12T08:00:00+00:00", value="6.7")

    # Withdrawn erroneous spike
    add(
        key="hba1c-2023-08-err",
        rev=1,
        source="medplum-lab",
        effective="2023-08-01T10:00:00+00:00",
        received="2023-08-02T08:00:00+00:00",
        value="12.0",
        lifecycle=ObservationLifecycle.ENTERED_IN_ERROR,
    )

    # Device/method change segment (same unit, annotated split)
    add(
        key="hba1c-2024-04",
        rev=1,
        source="medplum-lab",
        effective="2024-04-15T10:00:00+00:00",
        received="2024-04-16T10:00:00+00:00",
        value="6.6",
        method="hba1c-enymatic",
        device="device-lab-b",
    )

    # Incompatible unit row (should force abstain when included without conversion)
    add(
        key="hba1c-bad-unit",
        rev=1,
        source="medplum-lab",
        effective="2024-05-01T10:00:00+00:00",
        received="2024-05-02T10:00:00+00:00",
        value="42",
        method="hba1c-hplc",
        device="device-lab-a",
    )
    # Patch bad unit on last add — override unit via new object
    rows[-1] = VersionedNumericObservation(
        revision_id=rows[-1].revision_id,
        observation_key=rows[-1].observation_key,
        patient_id=rows[-1].patient_id,
        source_id=rows[-1].source_id,
        source_revision_number=rows[-1].source_revision_number,
        loinc_code=rows[-1].loinc_code,
        display=rows[-1].display,
        value=rows[-1].value,
        unit="mmol/mol",
        method_code=rows[-1].method_code,
        device_id=rows[-1].device_id,
        effective_at=rows[-1].effective_at,
        received_at=rows[-1].received_at,
        lifecycle=rows[-1].lifecycle,
        predecessor_revision_id=rows[-1].predecessor_revision_id,
        fhir_resource_id=rows[-1].fhir_resource_id,
    )

    return rows


def corpus_without_bad_unit(patient_id: str) -> List[VersionedNumericObservation]:
    return [o for o in demo_hba1c_observation_corpus(patient_id) if o.unit == "%"]


def corpus_pre_correction_checkpoint(patient_id: str) -> List[VersionedNumericObservation]:
    """Observations known before the July correction revision landed."""
    return [
        o
        for o in demo_hba1c_observation_corpus(patient_id)
        if o.unit == "%"
        and not (o.observation_key == "hba1c-2023-07" and o.source_revision_number == 2)
        and o.observation_key != "hba1c-bad-unit"
    ]