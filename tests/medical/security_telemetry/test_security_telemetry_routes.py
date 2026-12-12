from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_security_telemetry_routes import router
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER

_HEADERS = {
    FIXTURE_ACTOR_HEADER: "site-policy-operator",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


def test_security_telemetry_health_and_auth_event(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "1")
    monkeypatch.setenv("S3M_MEDX_SECURITY_EVENTS_DB", str(tmp_path / "ev.db"))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    health = client.get("/api/medical/security_telemetry/health")
    assert health.status_code == 200
    assert health.json()["chain_ok"] is True

    resp = client.post(
        "/api/medical/security_telemetry/events/synthetic/auth",
        headers=_HEADERS,
        json={"activity": "login_failure", "actor_id": "dr.test@sim.local", "success": False},
    )
    assert resp.status_code == 200
    listed = client.get("/api/medical/security_telemetry/events", headers=_HEADERS)
    assert listed.status_code == 200
    assert listed.json()["items"]
