"""Clinician grounding ask endpoint (MX-51)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_grounding_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN


def test_grounding_ask_returns_pack_and_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.post(
        "/api/medical/grounding/ask",
        json={
            "question": "SLCO1B1 statin evidence",
            "domains": ["literature", "trials"],
            "patient_ref": "synthetic-demo",
        },
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "DRAFT" in body["draft_notice"]
    assert body["pack"]["items"]
    assert body["answer"]["basis"]["sources"]
