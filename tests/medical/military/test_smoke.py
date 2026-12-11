from fastapi.testclient import TestClient
from fastapi import FastAPI

from src.api.medical_military_routes import router
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from tests.medical.military.conftest import make_clinician


def test_military_health_smoke(isolated_military_store) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_medx_workflow_fixture_principal] = make_clinician
    client = TestClient(app)
    resp = client.get("/api/medical/military/health")
    assert resp.status_code == 200
    assert resp.json()["domain"] == "military"
