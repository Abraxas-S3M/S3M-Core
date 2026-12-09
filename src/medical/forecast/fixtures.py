"""Synthetic PET fixtures for MEDX forecast ledger rehearsal scenarios."""

from __future__ import annotations

from typing import Any, Dict, Tuple

from src.medical.forecast.constants import HBA1C_LOINC
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime


TENANT_FORECAST_DEMO = "tenant-forecast-demo"
PATIENT_FORECAST_DEMO = "patient-synthetic-forecast-001"
NS_LAB = "urn:medx:synthetic:lab"


def _hba1c_payload(value: float) -> Dict[str, Any]:
    return {
        "loinc": HBA1C_LOINC,
        "display": "SYNTHETIC HbA1c",
        "quantity": {"value": value, "unit": "%"},
    }


def seed_forecast_demo_patient(
    service: PatientEvidenceService,
    principal: MedxPrincipal | None = None,
) -> Dict[str, Any]:
    """Ingest three checkpoint-separated HbA1c observations for forecast provenance tests."""
    principal = principal or MedxPrincipal.demo(tenant_id=TENANT_FORECAST_DEMO, patient_id=PATIENT_FORECAST_DEMO)
    commits: list[int] = []
    scenarios = [
        ("obs-baseline", "v1", 6.1),
        ("obs-mid", "v1", 6.8),
        ("obs-followup", "v1", 7.4),
    ]
    revision_ids: list[str] = []
    for upstream_id, ver, val in scenarios:
        res = service.intake(
            principal,
            patient_id=PATIENT_FORECAST_DEMO,
            source_namespace=NS_LAB,
            resource_type="Observation",
            upstream_id=upstream_id,
            payload=_hba1c_payload(val),
            upstream_version=ver,
            clinical_time=ClinicalTime(f"2024-06-01T12:00:00Z", "instant", False),
        )
        if res.commit_seq is not None:
            commits.append(int(res.commit_seq))
        if res.revision_id:
            revision_ids.append(res.revision_id)
    return {
        "tenant_id": TENANT_FORECAST_DEMO,
        "patient_id": PATIENT_FORECAST_DEMO,
        "checkpoints": commits,
        "revision_ids": revision_ids,
        "synthetic_only": True,
    }


def intake_outcome_followup(
    service: PatientEvidenceService,
    principal: MedxPrincipal,
    *,
    value: float,
    upstream_version: str = "v2",
) -> Tuple[str, int]:
    """Follow-up outcome observation — may correct prior outcome via new upstream version."""
    res = service.intake(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        source_namespace=NS_LAB,
        resource_type="Observation",
        upstream_id="obs-followup",
        payload=_hba1c_payload(value),
        upstream_version=upstream_version,
        clinical_time=ClinicalTime("2024-09-01T12:00:00Z", "instant", False),
        amended=True,
    )
    assert res.revision_id and res.commit_seq is not None
    return res.revision_id, int(res.commit_seq)