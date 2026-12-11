"""CDS Hooks discovery, SLCO1B1 + simvastatin cards, JWT validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.smart_interop.cds_jwt import mint_test_cds_jwt
from src.medical.smart_interop.config import clear_smart_interop_config_cache
from src.medical.smart_interop.store import SmartInteropStore
from src.medical.workflow.demo_app import create_medx_demo_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "smart.db"
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_CDS_JWT_SECRET", "medx-synthetic-cds-jwt-secret-test-only")
    clear_smart_interop_config_cache()
    SmartInteropStore(str(db)).migrate()
    return TestClient(create_medx_demo_app())


def _auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {mint_test_cds_jwt()}"}


def test_cds_discovery_schema(client: TestClient) -> None:
    resp = client.get("/cds-services/")
    assert resp.status_code == 200
    body = resp.json()
    assert "services" in body
    hooks = {s["hook"] for s in body["services"]}
    assert hooks == {"patient-view", "order-select", "order-sign"}
    for svc in body["services"]:
        assert "prefetch" in svc and svc.get("id")


def test_cds_order_select_simvastatin_slco1b1_card(client: TestClient) -> None:
    payload = {
        "hook": "order-select",
        "hookInstance": "test-1",
        "context": {
            "patientId": "Patient/synthetic-smart-01",
            "draftMedication": {
                "code": {"coding": [{"display": "Simvastatin 40 MG Oral Tablet"}]},
            },
        },
    }
    resp = client.post("/cds-services/order-select", json=payload, headers=_auth_headers())
    assert resp.status_code == 200, resp.text
    cards = resp.json()["cards"]
    assert cards
    joined = " ".join(c["summary"] for c in cards)
    assert "SLCO1B1" in joined or "simvastatin" in joined.lower()
    for card in cards:
        assert "DRAFT" in card["summary"]
        for suggestion in card.get("suggestions") or []:
            assert suggestion.get("isRecommended") is False


def test_cds_jwt_required(client: TestClient) -> None:
    resp = client.post("/cds-services/order-select", json={"hook": "order-select", "context": {}})
    assert resp.status_code == 401


def test_cds_feedback_logged(client: TestClient) -> None:
    resp = client.post(
        "/cds-services/feedback",
        json={"hook": "order-select", "card": "medx-interaction-0", "outcome": "overridden"},
        headers=_auth_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["feedback_id"]
