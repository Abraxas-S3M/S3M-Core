from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_payer_routes import router


def test_payer_domain_router_mounted() -> None:
    """Smoke: payer router exposes unauthenticated CDS Hooks discovery for MX-23 proxy."""
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get("/api/medical/payer/cds-hooks")
    assert resp.status_code == 200
    assert resp.json()["services"][0]["id"] == "medx-payer-crd-synthetic"
