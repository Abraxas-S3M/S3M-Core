"""Hospital workbench model drafts — provenance chips and session-scoped review."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.hospital_launch import config as launch_config
from src.medical.workflow.hospital_launch.constants import SESSION_COOKIE
from src.medical.workflow.hospital_launch.store import HospitalLaunchStore
from src.medical.workflow.seed_demo import IMAGING_RECORD_ID, reset_demo_database, seed_demo_workflow
from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID

LAUNCH = "/api/medx/workflow/hospital-launch/demo"
CLIN_HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def bridge_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    wf_db = tmp_path / "workflow.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(wf_db))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(tmp_path / "cb.sqlite3"))
    reset_connection_cache()
    launch_config.load_source_patient_mappings.cache_clear()
    launch_config.load_launch_grants.cache_clear()
    launch_config.load_idp_users.cache_clear()
    reset_demo_database(db_path=wf_db)
    seed_demo_workflow(db_path=wf_db)
    HospitalLaunchStore().migrate()
    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def _hospital_session(client: TestClient) -> None:
    assert (
        client.post(
            f"{LAUNCH}/idp/login",
            json={"username": "dr.radiologist@hospital-sim.local", "password": "synthetic-radiologist"},
        ).status_code
        == 200
    )
    launch = client.post(
        f"{LAUNCH}/ehr/launch",
        json={"iss": "https://ehr.sim.local/fhir", "encounter_id": "enc-demo06-imaging-2026-02-18"},
    ).json()
    code = client.post(f"{LAUNCH}/authorize", json={"launch": launch["launch"]}).json()["authorization_code"]
    ex = client.post(f"{LAUNCH}/session/exchange", json={"code": code})
    assert ex.status_code == 200
    assert SESSION_COOKIE in ex.cookies


def test_model_review_provenance_and_dismiss(bridge_client: TestClient) -> None:
    bridge_client.post(
        "/api/medx/workflow/demo/controls/material-amendment",
        headers=CLIN_HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    _hospital_session(bridge_client)
    review = bridge_client.get(f"{LAUNCH}/workbench/model-review?language=en")
    assert review.status_code == 200
    body = review.json()
    assert body["integrated"] is True
    assert body["disagreement"] is True
    assert len(body["items"]) >= 2
    chip = body["items"][0]["provenance"]
    assert chip["draft_status"] == "clinician_review_required"
    assert "model_id" in chip
    ar = bridge_client.get(f"{LAUNCH}/workbench/model-review?language=ar")
    assert ar.json()["ui_strings"]["draft_banner"].startswith("مسودة")

    cand = body["items"][0]
    dismiss = bridge_client.post(
        f"{LAUNCH}/workbench/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        json={
            "action": "dismiss",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": body["current_evidence_revision_id"],
            "dismiss_reason": "synthetic reject",
            "idempotency_key": "wb-test-dismiss",
        },
    )
    assert dismiss.status_code == 200
    assert dismiss.json().get("follow_up") is None
