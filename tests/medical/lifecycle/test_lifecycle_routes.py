"""MX-44 — lifecycle API smoke with policy_admin fixture principal."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

_ENV = {
    "S3M_MEDX_API_ENABLED": "true",
    "S3M_MEDX_WORKFLOW_ENABLED": "true",
    "S3M_MEDX_INFERENCE_ENABLED": "false",
}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for key, val in _ENV.items():
        monkeypatch.setenv(key, val)
    return TestClient(app)


def _admin_headers() -> dict[str, str]:
    return {
        "X-Medx-Fixture-Actor": "site-policy-operator",
        "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
    }


def test_lifecycle_inventory_status(client: TestClient) -> None:
    resp = client.get("/api/medical/lifecycle/inventory/status", headers=_admin_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["complete"] is True
    assert body["store_count"] >= 1


def test_legal_hold_and_retention_dry_run(client: TestClient) -> None:
    hold = client.post(
        "/api/medical/lifecycle/legal-hold",
        headers=_admin_headers(),
        json={"tenant_id": "synthetic-tenant-a", "reason": "synthetic-test", "patient_id": "p-test"},
    )
    assert hold.status_code == 200
    hold_id = hold.json()["hold_id"]
    dry = client.post(
        "/api/medical/lifecycle/retention/dry-run",
        headers=_admin_headers(),
        json={
            "store_id": "telehealth",
            "candidates": [
                {
                    "record_id": "r1",
                    "tenant_id": "synthetic-tenant-a",
                    "patient_id": "p-test",
                    "reason": "expired",
                }
            ],
        },
    )
    assert dry.status_code == 200
    assert dry.json()["skipped_legal_hold"] == 1
    release = client.delete(f"/api/medical/lifecycle/legal-hold/{hold_id}", headers=_admin_headers())
    assert release.status_code == 200
