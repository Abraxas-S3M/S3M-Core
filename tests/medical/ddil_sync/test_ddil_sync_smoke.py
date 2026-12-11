from fastapi.testclient import TestClient
from fastapi import FastAPI

from src.api.medical_ddil_sync_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN


def test_ddil_sync_health_smoke(ddil_consent_db, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "1")
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get(
        "/api/medical/ddil_sync/health",
        headers={
            FIXTURE_ACTOR_HEADER: "care-team-coordinator",
            FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["domain"] == "ddil_sync"
