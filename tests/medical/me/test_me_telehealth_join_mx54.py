"""MX-54 telehealth join-token hardening and worklist visit_id."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.patient_companion.constants import DEMO_PATIENT_ACTOR_ID
from src.medical.scheduling.worklist import build_worklist
from src.medical.scheduling.worklist_seed import seed_worklist_demo_day
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow

PATIENT_HEADERS = {
    "X-Medx-Fixture-Actor": DEMO_PATIENT_ACTOR_ID,
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
CLIN_HEADERS = {
    "X-Medx-Fixture-Actor": "demo-clinician",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
OTHER_PATIENT_HEADERS = {
    "X-Medx-Fixture-Actor": "synthetic-patient-other",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def join_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, str]:
    wf = tmp_path / "wf.db"
    sched = tmp_path / "sched.db"
    me_db = tmp_path / "me.db"
    th_db = tmp_path / "th.db"
    audit = tmp_path / "audit.db"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(wf))
    monkeypatch.setenv("S3M_MEDX_SCHEDULING_DB", str(sched))
    monkeypatch.setenv("S3M_MEDX_ME_DB", str(me_db))
    monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", str(th_db))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit))
    monkeypatch.setenv("MEDX_TELEHEALTH_FAKE_MEDIA", "1")
    monkeypatch.setenv("LIVEKIT_PUBLIC_URL", "wss://synthetic.example.livekit/ws")
    from src.medical.me.store import clear_patient_me_store_cache
    from src.medical.scheduling.service import get_scheduling_service, reset_scheduling_service_cache
    from src.medical.telehealth.service import clear_telehealth_service_cache
    from src.medical.workflow.db import reset_connection_cache

    reset_connection_cache()
    reset_scheduling_service_cache()
    clear_telehealth_service_cache()
    clear_patient_me_store_cache()
    from src.medical.patient_companion.binding import upsert_verified_binding
    from src.medical.workflow.db import get_medx_workflow_connection

    reset_demo_database(db_path=wf)
    seeded = seed_demo_workflow(db_path=wf)
    seed_worklist_demo_day(get_scheduling_service())
    conn = get_medx_workflow_connection()
    conn.execute(
        "INSERT INTO medx_patient (patient_id, display_name, synthetic_seed) VALUES (?, ?, ?);",
        ("patient-wl-099-other", "Other Synthetic Patient", 99),
    )
    conn.commit()
    upsert_verified_binding(
        binding_id="binding-other-patient",
        tenant_id="synthetic-tenant-a",
        actor_id="synthetic-patient-other",
        patient_id="patient-wl-099-other",
        verified_at="2026-01-01T00:00:00+00:00",
    )
    _ = seeded

    from src.medical.workflow.demo_app import create_medx_demo_app

    client = TestClient(create_medx_demo_app())
    up = client.get(
        "/api/medx/me/appointments",
        params={"when": "upcoming"},
        headers=PATIENT_HEADERS,
    )
    assert up.status_code == 200
    tele = next(i for i in up.json()["items"] if i["channel"] == "telehealth")
    visit_id = tele["visit_id"]
    assert visit_id
    return client, visit_id


def test_join_token_uses_session_identity(join_env: tuple[TestClient, str]) -> None:
    client, visit_id = join_env
    resp = client.post(
        f"/api/medx/workflow/telehealth/visits/{visit_id}/join-token",
        json={"ttl_seconds": 300, "participant_identity": "spoofed-evil"},
        headers=PATIENT_HEADERS,
    )
    assert resp.status_code == 200
    body = resp.json()
    profile = client.get("/api/medx/me", headers=PATIENT_HEADERS).json()
    assert body["participant_identity"] == profile["patient"]["id"]
    assert body["media_url"].startswith("wss://")
    assert body["provider"] == "fake"
    assert body["token"]


def test_join_token_denies_non_participant(join_env: tuple[TestClient, str]) -> None:
    client, visit_id = join_env
    denied = client.post(
        f"/api/medx/workflow/telehealth/visits/{visit_id}/join-token",
        json={"ttl_seconds": 300},
        headers=OTHER_PATIENT_HEADERS,
    )
    assert denied.status_code == 403
    assert denied.json()["detail"] == "not_a_participant"


def test_clinician_join_allowed(join_env: tuple[TestClient, str]) -> None:
    client, visit_id = join_env
    resp = client.post(
        f"/api/medx/workflow/telehealth/visits/{visit_id}/join-token",
        json={"ttl_seconds": 300},
        headers=CLIN_HEADERS,
    )
    assert resp.status_code == 200
    assert resp.json()["participant_identity"] == "demo-clinician"


def test_worklist_telehealth_includes_visit_id(join_env: tuple[TestClient, str]) -> None:
    client, visit_id = join_env
    up = client.get(
        "/api/medx/me/appointments",
        params={"when": "upcoming"},
        headers=PATIENT_HEADERS,
    ).json()
    tele_appt = next(i for i in up["items"] if i["visit_id"] == visit_id)
    worklist_day = date.fromisoformat(tele_appt["start"][:10])
    from src.medical.scheduling.service import get_scheduling_service

    principal = MedxWorkflowPrincipal(
        actor_id="demo-clinician",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset(),
        auth_source="test",
    )
    wl = build_worklist(
        get_scheduling_service(),
        principal=principal,
        day=worklist_day,
        clinician_id="demo-clinician",
    )
    match = next((i for i in wl.items if i.appointment_id == tele_appt["appointment_id"]), None)
    assert match is not None
    assert match.visit_id == visit_id


def test_livekit_public_url_rejects_non_wss(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEKIT_PUBLIC_URL", "https://not-wss.example")
    from src.medical.telehealth.media_url import resolve_livekit_public_wss_url

    with pytest.raises(ValueError):
        resolve_livekit_public_wss_url()
