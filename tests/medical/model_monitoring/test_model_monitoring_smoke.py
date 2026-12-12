from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_model_monitoring_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

_ADMIN_HEADERS = {
    FIXTURE_ACTOR_HEADER: "site-policy-operator",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


def test_model_monitoring_health_smoke(monkeypatch) -> None:
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "1")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "1")
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get("/api/medical/model_monitoring/health", headers=_ADMIN_HEADERS)
    assert resp.status_code == 200
    assert resp.json()["domain"] == "model_monitoring"
