"""HTTP smoke for precision signature and differential routes."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_precision_routes import router
from src.medical.genomics import seed as genomics_seed
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN


def test_signature_and_differential_routes(monkeypatch, precision_consent) -> None:
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    conn = get_medx_workflow_connection()
    genomics_seed.seed_genomics_demo_case(conn)

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    from tests.medical._mx13_consent import seed_clinician_care_coordination

    seed_clinician_care_coordination(
        db_path=__import__("os").environ.get("S3M_MEDX_CONSENT_DB", ""),
        clinician_actor="care-team-genetics",
        patient_refs=("patient-demo-genomics-primary",),
    )
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-genetics",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    patient = "patient-demo-genomics-primary"

    sig = client.get(f"/api/medical/precision/{patient}/signature", headers=headers)
    assert sig.status_code == 200
    body = sig.json()
    assert body["draft_notice"].startswith("DRAFT")
    assert body["sections"]
    genome = next(s for s in body["sections"] if s["section_key"] == "genome")
    assert genome["source_facts"]

    diff = client.post(
        f"/api/medical/precision/{patient}/differential",
        headers=headers,
        json={
            "findings": {"fever": True, "crackles": True},
            "finding_provenance": {
                "fever": [{"fact_id": "syn-fever", "domain": "rpm"}],
                "crackles": [{"fact_id": "syn-crackles", "domain": "exam"}],
            },
            "request_narrative": True,
        },
    )
    assert diff.status_code == 200
    dbody = diff.json()
    assert dbody["decision_support_label"]
    assert dbody["numeric"]["differential"][-1]["dx_id"] == "other_or_not_listed"
    assert dbody["finding_provenance"]
