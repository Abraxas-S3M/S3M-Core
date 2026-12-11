"""Smoke tests for research_lab auto-mounted router."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_research_lab_routes import router
from src.medical.research_lab.store import reset_research_lab_connection_cache
from src.medical.research_lab.service import reset_research_lab_service_cache


def test_research_lab_health_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDX_RESEARCH_LAB_DB_PATH", str(tmp_path / "lab.db"))
    reset_research_lab_connection_cache()
    reset_research_lab_service_cache()
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get("/api/medical/research_lab/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["domain"] == "research_lab"
    assert "DRAFT" in body["draft_notice"]
