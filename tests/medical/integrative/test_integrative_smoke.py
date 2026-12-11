from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_integrative_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN


def test_integrative_health_smoke(integrative_service) -> None:
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.get("/api/medical/integrative/health", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["domain"] == "integrative"
