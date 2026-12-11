"""HTTP smoke for precision treatment route scoring (MX-21)."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_precision_routes import router
from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

CLINICIAN = "care-team-radiologist"


def test_precision_score_and_explain_routes(tmp_path, monkeypatch) -> None:
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    monkeypatch.setenv("S3M_MEDX_PRECISION_SCORES_DB", str(tmp_path / "scores.db"))
    monkeypatch.setenv("S3M_MEDX_PRECISION_OUTCOMES_DB", str(tmp_path / "outcomes.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(tmp_path / "lifecycle.db"))
    import src.medical.precision.treatment_route_service as trs_module

    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    MedxConsentService().create_grant(
        patient_ref="syn-patient",
        issuer_patient_actor_id="patient-issuer",
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["care_coordination"],
        purposes=["precision_treatment_scoring"],
    )
    trs_module._service = None

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    payload = {
        "candidates": [
            {
                "route_id": "nutrition",
                "label": "Nutrition program",
                "domain": "nutrition",
                "role": "foundation",
                "certainty": "HIGH",
            }
        ]
    }
    resp = client.post("/api/medical/precision/syn-patient/routes/score", json=payload, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["draft_notice"].startswith("DRAFT")
    assert body["ranked"][0]["weights_version"]
    score_id = body["ranked"][0]["score_id"]
    expl = client.get(
        f"/api/medical/precision/syn-patient/routes/{score_id}/explanation",
        headers=headers,
    )
    assert expl.status_code == 200
    detail = expl.json()
    assert detail["reasons"]
    assert detail["inputs_hash"]
