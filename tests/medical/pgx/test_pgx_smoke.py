from fastapi.testclient import TestClient
from fastapi import FastAPI

from src.api.medical_pgx_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN


def test_pgx_health_smoke(_medx_pgx_env) -> None:  # noqa: ANN001 — pytest fixture
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.get("/api/medical/pgx/health", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["domain"] == "pgx"
