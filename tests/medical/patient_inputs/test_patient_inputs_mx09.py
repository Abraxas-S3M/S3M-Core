"""MX-09 — patient inputs provenance, OFF non-persistence, PRO routing, PET timeline."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_patient_inputs_routes import router
from src.medical.evidence_twin.fixtures import FEED_LAB_A, FEED_LAB_B, INTERNAL_PATIENT_VERIFIED, TENANT_ALPHA
from src.medical.evidence_twin.service import PatientEvidenceTwinService
from src.medical.patient_inputs.models import (
    EntryProvenance,
    LifestyleObservationRequest,
    MealLogRequest,
    ProInstrumentAnswer,
    ProSubmissionRequest,
    ProvenanceSource,
    SupplementScanRequest,
)
from src.medical.patient_inputs.service import PatientInputsService
from src.medical.access_lifecycle.consent_service import MedxConsentService
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _principal(*, patient: bool = True) -> MedxWorkflowPrincipal:
    caps = {MedxCapability.PATIENT_RESPOND, MedxCapability.READ} if patient else {MedxCapability.READ}
    grants = {INTERNAL_PATIENT_VERIFIED} if patient else set()
    return MedxWorkflowPrincipal(
        actor_id="syn-patient-actor",
        tenant_id=TENANT_ALPHA,
        capabilities=frozenset(caps),
        patient_grants=frozenset(grants),
        source_grants=frozenset(),
        auth_source="synthetic_test",
    )


def _clinician() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="syn-clinician",
        tenant_id=TENANT_ALPHA,
        capabilities=frozenset({MedxCapability.REVIEW, MedxCapability.READ}),
        patient_grants=frozenset({INTERNAL_PATIENT_VERIFIED}),
        source_grants=frozenset(),
        auth_source="synthetic_test",
    )


def _prov() -> EntryProvenance:
    now = datetime.now(timezone.utc)
    return EntryProvenance(
        source=ProvenanceSource.PATIENT,
        measured_at=now,
        entered_at=now,
        verified=False,
    )


def test_off_lookup_not_persisted(patient_inputs_service: PatientInputsService) -> None:
    req = MealLogRequest(
        patient_id=INTERNAL_PATIENT_VERIFIED,
        barcode="3017620422003",
        free_text="Hazelnut snack",
        provenance=_prov(),
    )
    result = patient_inputs_service.log_meal(
        principal=_principal(), patient_id=INTERNAL_PATIENT_VERIFIED, req=req
    )
    assert "off_ephemeral_lookup" in result
    body = result["body"]
    assert "_off_ephemeral_lookup" not in body
    assert "product_name" not in body
    assert "Hazelnut spread" not in json.dumps(body)
    assert body["barcode_resolution"]["persisted"] is False
    raw = patient_inputs_service._store._conn.execute(  # noqa: SLF001
        "SELECT body FROM patient_input_entry WHERE entry_id=?",
        (result["entry_id"],),
    ).fetchone()[0]
    assert "3017620422003" in raw
    assert "Hazelnut spread" not in raw
    assert "SYNTHETIC OFF LOOKUP" not in raw


def test_usda_barcode_persisted_description(patient_inputs_service: PatientInputsService) -> None:
    req = MealLogRequest(
        patient_id=INTERNAL_PATIENT_VERIFIED,
        barcode="062825001234",
        provenance=_prov(),
    )
    result = patient_inputs_service.log_meal(
        principal=_principal(), patient_id=INTERNAL_PATIENT_VERIFIED, req=req
    )
    assert "yogurt" in result["body"]["barcode_resolution"]["description"].lower()


def test_provenance_on_every_entry(patient_inputs_service: PatientInputsService) -> None:
    svc = patient_inputs_service
    meal = svc.log_meal(
            principal=_principal(),
            patient_id=INTERNAL_PATIENT_VERIFIED,
            req=MealLogRequest(patient_id=INTERNAL_PATIENT_VERIFIED, free_text="dates", provenance=_prov()),
        )
    assert meal["provenance"]["verified"] is False
    assert meal["provenance"]["source"] == "patient"
    supp = svc.log_supplement(
        principal=_principal(),
        patient_id=INTERNAL_PATIENT_VERIFIED,
        req=SupplementScanRequest(
            patient_id=INTERNAL_PATIENT_VERIFIED,
            dsld_product_id="dsld-syn-1001",
            provenance=_prov(),
        ),
    )
    assert supp["provenance"]["verified"] is False


def test_positive_pro_routes_care_team_task(patient_inputs_service: PatientInputsService) -> None:
    req = ProSubmissionRequest(
        patient_id=INTERNAL_PATIENT_VERIFIED,
        instrument_key="phq9",
        answers=[ProInstrumentAnswer(link_id="phq9-q9", value=2)],
        provenance=_prov(),
    )
    out = patient_inputs_service.submit_pro(
        principal=_principal(), patient_id=INTERNAL_PATIENT_VERIFIED, req=req
    )
    assert out["care_team_tasks"]
    tasks = patient_inputs_service._store.list_risk_tasks(patient_id=INTERNAL_PATIENT_VERIFIED)  # noqa: SLF001
    assert tasks[0].reason == "positive_pro_screen_item"


def test_evidence_twin_timeline_includes_patient_source_labels(
    patient_inputs_service: PatientInputsService,
) -> None:
    patient_inputs_service.log_meal(
            principal=_principal(),
            patient_id=INTERNAL_PATIENT_VERIFIED,
            req=MealLogRequest(
            patient_id=INTERNAL_PATIENT_VERIFIED,
            cultural_food_id="gulf-kabsa",
            provenance=_prov(),
        ),
    )
    pet = PatientEvidenceTwinService()
    timeline = pet.evidence_timeline(
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
    )
    patient_events = [e for e in timeline if e.get("patient_reported")]
    assert patient_events, "expected merged patient-reported timeline events"
    lineage = patient_events[0]["source_lineage"][0]
    assert lineage.get("source_label", "").startswith("patient")
    assert lineage.get("verified") is False


def test_clinician_bundle_groups_patient_reported(patient_inputs_service: PatientInputsService) -> None:
    patient_inputs_service.log_lifestyle(
            principal=_principal(),
            patient_id=INTERNAL_PATIENT_VERIFIED,
            req=LifestyleObservationRequest(
            patient_id=INTERNAL_PATIENT_VERIFIED,
            category="sleep",
            schema_type="omnh:SleepDuration",
            payload={"hours": 6.5},
            provenance=_prov(),
        ),
    )
    bundle = patient_inputs_service.clinician_bundle(
        principal=_clinician(),
        patient_id=INTERNAL_PATIENT_VERIFIED,
    )
    assert bundle.patient_reported
    assert bundle.verified_clinical_stub == []


def test_api_smoke(patient_inputs_service: PatientInputsService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    _ = MedxConsentService()
    from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal

    app = FastAPI()
    app.include_router(router, prefix="/api/medx")
    app.dependency_overrides[get_medx_workflow_fixture_principal] = lambda: _principal()
    client = TestClient(app)
    now = datetime.now(timezone.utc).isoformat()
    resp = client.post(
        "/api/medx/patient-inputs/meals/json",
        json={
            "patient_id": INTERNAL_PATIENT_VERIFIED,
            "free_text": "Labneh",
            "provenance": {"source": "patient", "measured_at": now},
        },
    )
    assert resp.status_code == 200
    clinician = client.get(
        f"/api/medx/patient-inputs/clinician/{INTERNAL_PATIENT_VERIFIED}/bundle",
    )
    assert clinician.status_code == 200
    assert clinician.json()["patient_reported"]
