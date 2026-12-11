"""API smoke for imaging interop routes mounted on workflow router."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_imaging_interop_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture(autouse=True)
def _workflow_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")


def test_dicomweb_search_route_uses_recorded_fixture() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/medx/workflow")
    client = TestClient(app)
    resp = client.post(
        "/api/medx/workflow/imaging/interop/dicomweb/studies/search",
        headers=HEADERS,
        json={"patient_id": "synthetic-patient-demo"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["allowed"] is True
    assert len(body["studies"]) == 2


def test_monai_route_returns_403_when_not_admitted() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/medx/workflow")
    client = TestClient(app)
    resp = client.post(
        "/api/medx/workflow/imaging/interop/monai/sandbox/jobs",
        headers=HEADERS,
        json={"bundle_model_id": "monai_synthetic_ct_bundle", "study_instance_uids": ["1.2.3"]},
    )
    assert resp.status_code == 403
