"""FHIR Parameters shapes on terminology API routes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api import medical_terminology_routes
from src.api.server import app
from src.medical.terminology import service as terminology_service_module
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

_CLINICIAN_HEADERS = {
    "X-Medx-Fixture-Actor": "demo-clinician",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}


def test_lookup_parameters_shape(terminology_service, monkeypatch) -> None:
    terminology_service_module.get_terminology_service.cache_clear()
    monkeypatch.setattr(medical_terminology_routes, "get_terminology_service", lambda: terminology_service)
    client = TestClient(app)
    body = {
        "resourceType": "Parameters",
        "parameter": [
            {"name": "system", "valueCode": "rxnorm"},
            {"name": "code", "valueCode": "12345"},
        ],
    }
    response = client.post("/api/medical/terminology/$lookup", json=body, headers=_CLINICIAN_HEADERS)
    assert response.status_code == 200, response.text
    doc = response.json()
    assert doc["resourceType"] == "Parameters"
    names = [p.get("name") for p in doc.get("parameter") or []]
    assert "result" in names


def test_translate_parameters_shape(terminology_service, monkeypatch) -> None:
    terminology_service_module.get_terminology_service.cache_clear()
    monkeypatch.setattr(medical_terminology_routes, "get_terminology_service", lambda: terminology_service)
    client = TestClient(app)
    body = {
        "resourceType": "Parameters",
        "parameter": [
            {"name": "code", "valueCode": "E11.9"},
            {"name": "system", "valueCode": "http://hl7.org/fhir/sid/icd-10-cm"},
            {"name": "target", "valueCode": "http://id.who.int/icd/entity"},
        ],
    }
    response = client.post("/api/medical/terminology/$translate", json=body, headers=_CLINICIAN_HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["resourceType"] == "Parameters"


def test_patient_denied() -> None:
    client = TestClient(app)
    headers = {
        "X-Medx-Fixture-Actor": "synthetic-patient-demo",
        "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
    }
    response = client.get(
        "/api/medical/terminology/search",
        params={"system": "mesh", "filter": "diabetes"},
        headers=headers,
    )
    assert response.status_code == 403
