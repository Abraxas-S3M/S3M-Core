"""API route smoke for payer prior-authorization endpoints."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_payer_routes import router


def test_payer_cds_hooks_discovery_route() -> None:
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get("/api/medical/payer/cds-hooks")
    assert resp.status_code == 200
    assert resp.json()["services"]
