"""SMART App Launch PKCE flow with recorded sandbox token exchange."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.smart_interop.config import clear_smart_interop_config_cache
from src.medical.smart_interop.pkce import code_challenge_s256, generate_code_verifier
from src.medical.smart_interop.store import SmartInteropStore
from src.medical.workflow.demo_app import create_medx_demo_app
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "smart.db"
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("MEDX_SMART_INTEROP_DB", str(db))
    clear_smart_interop_config_cache()
    SmartInteropStore(str(db)).migrate()
    return TestClient(create_medx_demo_app())


def test_smart_pkce_launch_token_exchange(client: TestClient) -> None:
    verifier = generate_code_verifier()
    begin = client.post(
        "/api/medical/smart/launch/begin",
        headers=HEADERS,
        json={
            "redirect_uri": "https://app.example/callback",
            "launch_mode": "ehr",
            "code_verifier": verifier,
            "iss": "https://launch.smarthealthit.org/v/r4/fhir",
            "launch": "SYNTHETIC-LAUNCH-HANDLE",
        },
    )
    assert begin.status_code == 200, begin.text
    state = begin.json()["state"]
    assert begin.json()["code_challenge"] == code_challenge_s256(verifier)

    auth = client.post("/api/medical/smart/authorize", json={"state": state})
    assert auth.status_code == 200
    code = auth.json()["code"]

    token = client.post(
        "/api/medical/smart/token",
        headers=HEADERS,
        json={"code": code, "code_verifier": verifier},
    )
    assert token.status_code == 200, token.text
    body = token.json()
    assert body["token_id"]
    assert body["patient"]
    assert "access_token" not in body
    assert "DRAFT" in body["draft_notice"]
