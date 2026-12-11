from fastapi.testclient import TestClient
from fastapi import FastAPI

from src.api.medical_med_rec_routes import router
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from tests.medical.med_rec.conftest import make_clinician


def test_med_rec_health_smoke(med_rec_env) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_medx_workflow_fixture_principal] = make_clinician
    client = TestClient(app)
    resp = client.get("/api/medical/med_rec/health")
    assert resp.status_code == 200
    assert resp.json()["domain"] == "med_rec"
