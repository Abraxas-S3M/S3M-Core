"""HTTP smoke for POST /api/medical/interactions/screen."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_interactions_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN


def test_interaction_screen_route_returns_findings_with_provenance() -> None:
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.post(
        "/api/medical/interactions/screen",
        json={"items": ["warfarin", "ginkgo"], "phenotypes": {}},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["draft_notice"].startswith("DRAFT")
    assert body["findings"]
    for row in body["findings"]:
        assert row["source_id"]
        assert row["source_version"]
        assert row["evidence_pointer"]
