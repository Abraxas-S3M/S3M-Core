"""MX-22 — precision engine UI API and release gate."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_precision_routes import router
from src.medical.precision.ui_store import reset_precision_ui_store_cache
from src.medical.precision.ui_service import reset_precision_ui_service_cache
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

CASE_ID = "syn-precision-001"
HEADERS_CLIN = {
    "X-Medx-Fixture-Actor": "care-team-radiologist",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
HEADERS_PATIENT = {
    "X-Medx-Fixture-Actor": "demo-patient-alex",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    os.environ["S3M_MEDX_PRECISION_UI_DB"] = str(tmp_path / "precision_ui.db")
    reset_precision_ui_store_cache()
    reset_precision_ui_service_cache()
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_clinician_view_includes_gates_and_ceiling(client: TestClient) -> None:
    resp = client.get(f"/api/medical/precision/cases/{CASE_ID}/clinician", headers=HEADERS_CLIN)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ceiling_score"] == pytest.approx(0.88)
    gates = {r["gate"] for r in body["routes"] if r.get("gate")}
    assert "HOLD" in gates
    assert "DO NOT USE" in gates


def test_patient_view_blocked_until_release(client: TestClient) -> None:
    blocked = client.get(
        f"/api/medical/precision/cases/{CASE_ID}/patient",
        headers=HEADERS_PATIENT,
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "clinician_approval_required"
    approved = client.post(
        f"/api/medical/precision/cases/{CASE_ID}/patient-release",
        headers=HEADERS_CLIN,
    )
    assert approved.status_code == 200
    released = client.get(
        f"/api/medical/precision/cases/{CASE_ID}/patient?locale=en",
        headers=HEADERS_PATIENT,
    )
    assert released.status_code == 200
    assert released.json()["clinician_approved"] is True
    assert released.json()["explanation"]["headline"]


def test_mx21_scoring_modules_present() -> None:
    import importlib.util

    assert importlib.util.find_spec("src.medical.precision.treatment_route_score") is not None
    assert importlib.util.find_spec("src.medical.precision.n_of_1") is not None
