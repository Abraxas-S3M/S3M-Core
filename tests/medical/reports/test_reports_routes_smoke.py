"""API smoke for auto-discovered MEDX report routes."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_reports_routes import router
from src.medical.workflow import dependencies as workflow_dependencies
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal


def test_reports_k_anonymity_preview_route() -> None:
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    app = FastAPI()
    app.include_router(router, prefix="/api/medx")
    principal = resolve_fixture_principal("demo-clinician", MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    app.dependency_overrides[workflow_dependencies.get_medx_workflow_fixture_principal] = lambda: principal
    client = TestClient(app)
    resp = client.post(
        "/api/medx/reports/executive/k-anonymity/preview",
        json={"unit_buckets": [{"unit": "X", "condition": "y", "count": 5}]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["suppressed_cells"] == ["X|y"]
