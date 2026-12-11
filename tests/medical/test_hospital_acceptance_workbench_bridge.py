"""Hospital acceptance ↔ authoritative demo06 ↔ simulated EHR workbench HTTP bridge."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.hospital_acceptance.bindings import HospitalBindingStore
from src.medical.hospital_acceptance.constants import SITE_ALPHA_CONTRACT, SITE_BETA_CONTRACT
from src.medical.hospital_acceptance.site_contract import (
    load_site_contract,
    verify_cross_site_mpi_match,
)
from src.medical.patient_companion.constants import DEMO_PATIENT_ACTOR_ID
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.constants import DEMO06_CHECKPOINT_LABEL, WORKFLOW_FINDING_ID
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.demo_app import create_medx_demo_app
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.hospital_launch import config as launch_config
from src.medical.workflow.hospital_launch.constants import SESSION_COOKIE
from src.medical.workflow.hospital_launch.store import HospitalLaunchStore
from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow

DEMO06 = "/api/medx/workflow/synthetic-case/demo06"
LAUNCH = "/api/medx/workflow/hospital-launch/demo"
COMPANION = "/api/medx/workflow/patient-companion/demo"

CLIN_HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}
PATIENT_HEADERS = {
    FIXTURE_ACTOR_HEADER: DEMO_PATIENT_ACTOR_ID,
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def bridge_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    root = tmp_path / "dbs"
    root.mkdir()
    wf_db = tmp_path / "workflow.sqlite3"
    case_wf_db = tmp_path / "synthetic_case_workflow.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(root / "profile.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(root / "fhir_intake.db"))
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", str(root / "follow_up.db"))
    monkeypatch.setenv("S3M_MEDX_CASE_DB", str(root / "case.db"))
    monkeypatch.setenv("MEDX_DB_PATH", str(root / "persistence.db"))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(case_wf_db))
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(wf_db))
    launch_config.load_source_patient_mappings.cache_clear()
    launch_config.load_launch_grants.cache_clear()
    launch_config.load_idp_users.cache_clear()
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    from src.medical.workflow.db import reset_connection_cache

    reset_connection_cache()
    reset_demo_database(db_path=wf_db)
    seed_demo_workflow(db_path=wf_db)
    _ensure_companion_binding()
    HospitalLaunchStore().migrate()
    return TestClient(create_medx_demo_app())


def _finding_revision(client: TestClient) -> str:
    return str(client.get(f"{DEMO06}/finding", headers=CLIN_HEADERS).json()["revision_id"])


def _seed_demo06_amended(client: TestClient) -> str:
    assert client.post(f"{DEMO06}/reset", headers=CLIN_HEADERS).status_code == 200
    assert client.post(f"{DEMO06}/import/original", headers=CLIN_HEADERS).status_code == 200
    rev = _finding_revision(client)
    assert client.post(f"{DEMO06}/reviews", headers=CLIN_HEADERS, params={"expected_revision_id": rev}).status_code == 200
    assert client.post(f"{DEMO06}/follow-up/close", headers=CLIN_HEADERS).status_code == 200
    cp = client.post(f"{DEMO06}/checkpoints/pre-amendment", headers=CLIN_HEADERS).json()
    assert client.post(f"{DEMO06}/import/amended", headers=CLIN_HEADERS).status_code == 200
    client.post(f"{DEMO06}/import/amended", headers=CLIN_HEADERS)
    return str(cp["checkpoint_id"])


def _login_and_launch(client: TestClient) -> None:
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
    )
    assert launch.status_code == 200, launch.text
    code = client.post(f"{LAUNCH}/authorize", json={"launch": launch.json()["launch"]}).json()[
        "authorization_code"
    ]
    ex = client.post(f"{LAUNCH}/session/exchange", json={"code": code})
    assert ex.status_code == 200
    assert SESSION_COOKIE in ex.cookies


def _ensure_companion_binding() -> None:
    from src.medical.patient_companion.binding import seed_companion_binding_for_demo_patient
    from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema

    migrate_schema()
    conn = get_medx_workflow_connection()
    conn.execute(
        "INSERT OR IGNORE INTO medx_patient (patient_id, display_name, synthetic_seed) VALUES (?,?,1);",
        ("patient-demo-06", "Synthetic Demo 06"),
    )
    conn.commit()
    seed_companion_binding_for_demo_patient(patient_id="patient-demo-06", tenant_id="synthetic-tenant-a")


def _patient_contribution(client: TestClient) -> None:
    _ensure_companion_binding()
    resp = client.post(
        f"{COMPANION}/contributions",
        json={
            "client_request_id": "bridge-patient-req-001",
            "contribution_type": "symptom_diary",
            "occurred_at": "2024-03-15T10:00:00+00:00",
            "stated_source": "patient_portal",
            "symptom_diary": {"symptom_label": "dyspnea", "severity": 3, "notes": "synthetic bridge"},
        },
        headers=PATIENT_HEADERS,
    )
    assert resp.status_code == 200, resp.text


def test_two_site_bindings_share_upstream_mpi(tmp_path: Path) -> None:
    alpha = load_site_contract(SITE_ALPHA_CONTRACT)
    beta = load_site_contract(SITE_BETA_CONTRACT)
    mpi = verify_cross_site_mpi_match(alpha, beta)
    assert mpi["sites_match"] is True
    store = HospitalBindingStore(tmp_path / "bindings.db")
    a = store.authorize_binding(alpha, synthetic_label="test")
    b = store.authorize_binding(beta, synthetic_label="test")
    assert a["upstream_patient_id"] == b["upstream_patient_id"] == "patient-demo-06"
    store.close()


def test_workbench_resolves_authoritative_case_entities(bridge_client: TestClient) -> None:
    checkpoint_id = _seed_demo06_amended(bridge_client)
    _patient_contribution(bridge_client)
    _login_and_launch(bridge_client)

    home = bridge_client.get(f"{LAUNCH}/workbench/home")
    timeline = bridge_client.get(f"{LAUNCH}/workbench/timeline")
    follow = bridge_client.get(f"{LAUNCH}/workbench/follow-up")
    report = bridge_client.get(f"{LAUNCH}/workbench/amended-report")
    responses = bridge_client.get(f"{LAUNCH}/workbench/patient-responses")

    assert home.status_code == timeline.status_code == follow.status_code == 200
    assert report.status_code == 200
    assert responses.status_code == 200
    assert len(responses.json()["items"]) >= 1

    corr = home.json()["case_correlation"]
    ob_id = corr["obligation_id"]
    assert corr["integrated"] is True
    assert corr["finding_id"] == WORKFLOW_FINDING_ID
    assert timeline.json()["finding_id"] == WORKFLOW_FINDING_ID
    assert timeline.json()["obligation_id"] == ob_id
    assert follow.json()["authoritative_obligation_id"] == ob_id
    assert "medplum_synthetic_staging" in corr["principal"]["source_grants"]
    assert len(corr["fixture_versions"]["demo06_amended.envelope.json"]) == 64

    detail = bridge_client.get(f"{LAUNCH}/workbench/follow-up/obligations/{ob_id}")
    assert detail.status_code == 200
    assert detail.json()["obligation"]["obligation_id"] == ob_id
    assert "nodule" in (report.json().get("cited_passage") or "").lower()
    assert report.json()["source_passage"]["evidence_revision_id"]

    history = bridge_client.get(f"{DEMO06}/history/{checkpoint_id}", headers=CLIN_HEADERS)
    assert history.status_code == 200
    assert history.json().get("mode") == "historical"

    assert bridge_client.get("/medx-demo/").status_code == 200


def test_expired_launch_handle_rejected(bridge_client: TestClient) -> None:
    _login_and_launch = bridge_client.post(
        f"{LAUNCH}/idp/login",
        json={"username": "dr.radiologist@hospital-sim.local", "password": "synthetic-radiologist"},
    )
    assert _login_and_launch.status_code == 200
    launch = bridge_client.post(
        f"{LAUNCH}/ehr/launch",
        json={"iss": "https://ehr.sim.local/fhir", "encounter_id": "enc-demo06-imaging-2026-02-18"},
    ).json()
    from src.medical.workflow.db import get_medx_workflow_connection

    HospitalLaunchStore().migrate()
    expired = (datetime.now(timezone.utc) - timedelta(seconds=5)).replace(microsecond=0).isoformat()
    conn = get_medx_workflow_connection()
    conn.execute(
        "UPDATE medx_hospital_launch_pending SET expires_at=? WHERE launch_id=?;",
        (expired, launch["launch"]),
    )
    conn.commit()
    auth = bridge_client.post(f"{LAUNCH}/authorize", json={"launch": launch["launch"]})
    assert auth.status_code == 400


def test_revoked_source_grant_blocks_amended_passage(
    bridge_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_demo06_amended(bridge_client)
    _login_and_launch(bridge_client)

    baseline_grants = dict(launch_config.load_clinician_grants())

    def _revoked_grants():
        grants = dict(baseline_grants)
        row = grants["dr.radiologist@hospital-sim.local"]
        grants["dr.radiologist@hospital-sim.local"] = launch_config.ClinicianGrant(
            clinician_id=row.clinician_id,
            display_name=row.display_name,
            site_ids=row.site_ids,
            capabilities=row.capabilities,
            patient_grants=row.patient_grants,
            source_grants=(),
            revoked=False,
        )
        return grants

    monkeypatch.setattr(
        "src.medical.workflow.hospital_launch.principal.load_clinician_grants",
        _revoked_grants,
    )
    report = bridge_client.get(f"{LAUNCH}/workbench/amended-report")
    assert report.status_code == 403


def test_repeated_amendment_keeps_stable_obligation_id(bridge_client: TestClient) -> None:
    _seed_demo06_amended(bridge_client)
    _login_and_launch(bridge_client)
    first = bridge_client.get(f"{LAUNCH}/workbench/case-correlation").json()["obligation_id"]
    assert bridge_client.post(f"{DEMO06}/import/amended", headers=CLIN_HEADERS).status_code == 200
    second = bridge_client.get(f"{LAUNCH}/workbench/case-correlation").json()["obligation_id"]
    assert first == second
