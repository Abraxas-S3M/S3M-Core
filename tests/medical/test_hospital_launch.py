"""Hospital-context MEDX workbench launch — simulated EHR and local IdP."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.constants import WORKFLOW_FINDING_ID
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.demo_app import create_medx_demo_app
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.hospital_launch import config as launch_config
from src.medical.workflow.hospital_launch.constants import SESSION_COOKIE
from src.medical.workflow.hospital_launch.store import HospitalLaunchStore

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}

BASE = "/api/medx/workflow/hospital-launch/demo"


@pytest.fixture()
def medx_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "dbs"
    root.mkdir()
    wf_db = tmp_path / "workflow.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(root / "profile.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(root / "fhir_intake.db"))
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", str(root / "follow_up.db"))
    monkeypatch.setenv("S3M_MEDX_CASE_DB", str(root / "case.db"))
    monkeypatch.setenv("MEDX_DB_PATH", str(root / "persistence.db"))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(wf_db))
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(wf_db))
    launch_config.load_source_patient_mappings.cache_clear()
    launch_config.load_launch_grants.cache_clear()
    launch_config.load_idp_users.cache_clear()
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    HospitalLaunchStore().migrate()
    return wf_db


@pytest.fixture()
def client(medx_env: Path) -> TestClient:
    del medx_env
    return TestClient(create_medx_demo_app())


def _seed_demo06(client: TestClient) -> None:
    base = "/api/medx/workflow/synthetic-case/demo06"
    assert client.post(f"{base}/reset", headers=HEADERS).status_code == 200
    assert client.post(f"{base}/import/original", headers=HEADERS).status_code == 200
    assert client.post(f"{base}/reviews", headers=HEADERS, params={"expected_revision_id": _finding_revision(client)}).status_code == 200
    assert client.post(f"{base}/follow-up/close", headers=HEADERS).status_code == 200
    assert client.post(f"{base}/checkpoints/pre-amendment", headers=HEADERS).status_code == 200
    assert client.post(f"{base}/import/amended", headers=HEADERS).status_code == 200


def _finding_revision(client: TestClient) -> str:
    body = client.get("/api/medx/workflow/synthetic-case/demo06/finding", headers=HEADERS).json()
    return str(body["revision_id"])


def _login_idp(client: TestClient, username: str = "dr.radiologist@hospital-sim.local") -> None:
    passwords = {
        "dr.radiologist@hospital-sim.local": "synthetic-radiologist",
        "dr.revoked@hospital-sim.local": "synthetic-revoked",
    }
    resp = client.post(
        f"{BASE}/idp/login",
        json={"username": username, "password": passwords[username]},
    )
    assert resp.status_code == 200


def _full_launch(client: TestClient, encounter_id: str = "enc-demo06-imaging-2026-02-18") -> None:
    _login_idp(client)
    launch = client.post(
        f"{BASE}/ehr/launch",
        json={"iss": "https://ehr.sim.local/fhir", "encounter_id": encounter_id, "patient_id": "forged"},
    )
    assert launch.status_code == 200, launch.text
    lid = launch.json()["launch"]
    auth = client.post(f"{BASE}/authorize", json={"launch": lid})
    assert auth.status_code == 200, auth.text
    code = auth.json()["authorization_code"]
    ex = client.post(f"{BASE}/session/exchange", json={"code": code})
    assert ex.status_code == 200, ex.text
    assert SESSION_COOKIE in ex.cookies


def test_hospital_launch_happy_path_and_amended_passage(client: TestClient, medx_env: Path) -> None:
    del medx_env
    _seed_demo06(client)
    _full_launch(client)
    session = client.get(f"{BASE}/session")
    assert session.status_code == 200
    body = session.json()
    assert body["patient_id"] == "patient-demo-06"
    assert body["site_id"] == "site-synthetic-hospital-01"
    assert "authorization_code" not in body
    assert "token" not in str(body).lower() or "[REDACTED]" in str(body)

    home = client.get(f"{BASE}/workbench/home")
    assert home.status_code == 200
    assert home.json()["encounter"]["encounter_id"] == "enc-demo06-imaging-2026-02-18"

    report = client.get(f"{BASE}/workbench/amended-report")
    assert report.status_code == 200
    assert WORKFLOW_FINDING_ID == report.json()["finding_id"]
    assert "nodule" in (report.json().get("cited_passage") or "").lower()

    timeline = client.get(f"{BASE}/workbench/timeline?patient_id=patient-forged")
    assert timeline.status_code == 200
    assert timeline.json()["patient_id"] == "patient-demo-06"


def test_missing_encounter_context(client: TestClient) -> None:
    _login_idp(client)
    resp = client.post(
        f"{BASE}/ehr/launch",
        json={"iss": "https://ehr.sim.local/fhir", "encounter_id": "enc-does-not-exist"},
    )
    assert resp.status_code == 404


def test_revoked_clinician_denied_at_login(client: TestClient) -> None:
    resp = client.post(
        f"{BASE}/idp/login",
        json={"username": "dr.revoked@hospital-sim.local", "password": "synthetic-revoked"},
    )
    assert resp.status_code == 403


def test_replayed_authorization_code(client: TestClient) -> None:
    _login_idp(client)
    launch = client.post(
        f"{BASE}/ehr/launch",
        json={"iss": "https://ehr.sim.local/fhir", "encounter_id": "enc-demo06-imaging-2026-02-18"},
    ).json()
    auth = client.post(f"{BASE}/authorize", json={"launch": launch["launch"]})
    code = auth.json()["authorization_code"]
    assert client.post(f"{BASE}/session/exchange", json={"code": code}).status_code == 200
    replay = client.post(f"{BASE}/session/exchange", json={"code": code})
    assert replay.status_code == 400


def test_expired_hospital_session(client: TestClient, medx_env: Path) -> None:
    del medx_env
    _full_launch(client)
    session_id = client.cookies.get(SESSION_COOKIE)
    assert session_id
    store = HospitalLaunchStore()
    store.revoke_session(session_id)
    assert client.get(f"{BASE}/session").status_code == 401


def test_switch_between_authorized_encounters(client: TestClient) -> None:
    _full_launch(client)
    switched = client.post(
        f"{BASE}/session/switch-encounter",
        json={"encounter_id": "enc-demo07-ambulatory-2026-03-05", "patient_id": "patient-forged"},
    )
    assert switched.status_code == 200
    assert switched.json()["patient_id"] == "patient-demo-07"
    back = client.post(
        f"{BASE}/session/switch-encounter",
        json={"encounter_id": "enc-demo06-imaging-2026-02-18"},
    )
    assert back.json()["patient_id"] == "patient-demo-06"


def test_standalone_medx_demo_still_available(client: TestClient) -> None:
    assert client.get("/medx-demo/").status_code == 200
    assert client.get("/api/medx/workflow/demo/patient360", headers=HEADERS).status_code == 200


def test_wrong_site_encounter_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _login_idp(client)

    def _bad_encounters() -> dict:
        from src.medical.workflow.hospital_launch.config import LaunchEncounter

        return {
            "enc-wrong-site": LaunchEncounter(
                encounter_id="enc-wrong-site",
                site_id="site-synthetic-hospital-02",
                patient_upstream_id="patient-demo-06",
                display="wrong site",
                default_unresolved_finding_id=None,
                amended_report_upstream_id=None,
            )
        }

    from src.medical.workflow.hospital_launch import service as launch_service

    monkeypatch.setattr(launch_service, "load_encounters", _bad_encounters)
    resp = client.post(
        f"{BASE}/ehr/launch",
        json={"iss": "https://ehr.sim.local/fhir", "encounter_id": "enc-wrong-site"},
    )
    assert resp.status_code == 403
