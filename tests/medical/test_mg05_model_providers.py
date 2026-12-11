"""MG-05 model provider registry — admin API must never expose secrets."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.model_governance.mg05_service import mg05_admin_providers_view
from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "demo.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(tmp_path / "cb.sqlite3"))
    reset_connection_cache()
    reset_demo_database(db_path=db)
    seed_demo_workflow(db_path=db)
    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def test_mg05_admin_view_all_providers_disabled() -> None:
    payload = mg05_admin_providers_view()
    assert payload["secrets_surface"] == "none"
    providers = payload["providers"]
    assert providers
    assert all(p["enabled"] is False for p in providers)
    assert "api_key" not in str(payload).lower()


def test_mg05_http_endpoint(client: TestClient) -> None:
    resp = client.get("/api/medx/workflow/demo/model-governance/mg05/providers", headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["policy_version"].startswith("medx.model_providers.mg05")
    assert all(not p["enabled"] for p in body["providers"])
