"""MEDX API route smoke tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api.server import app

client = TestClient(app)


def test_medx_status_endpoint() -> None:
    resp = client.get("/api/medx/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["domain"] == "medx"
    assert body["autonomous_treatment_enabled"] is False


def test_medx_patient360_demo() -> None:
    resp = client.get("/api/medx/patient360/demo", params={"seed": 42})
    assert resp.status_code == 200
    body = resp.json()
    assert "SYNTHETIC" in body["synthetic_label"]
    assert body["ai_insights"]["human_review_required"] is True


def test_medx_fhir_backend_endpoint() -> None:
    resp = client.get("/api/medx/fhir/backend")
    assert resp.status_code == 200
    body = resp.json()
    assert body["primary"]["backend_id"] == "medplum"
    assert body["primary"]["live_connection"] is False
