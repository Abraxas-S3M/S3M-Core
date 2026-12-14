"""MX-54 cross-patient isolation — binding must not leak other patients' rows."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.patient_companion.binding import upsert_verified_binding
from src.medical.patient_companion.constants import DEMO_PATIENT_ACTOR_ID
from src.medical.me.seed import seed_me_demo_data
from src.medical.scheduling.service import get_scheduling_service, reset_scheduling_service_cache
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow

PATIENT_HEADERS = {
    "X-Medx-Fixture-Actor": DEMO_PATIENT_ACTOR_ID,
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
OTHER_PATIENT = "patient-wl-099-other"


@pytest.fixture()
def cross_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    wf = tmp_path / "wf.db"
    sched = tmp_path / "sched.db"
    me_db = tmp_path / "me.db"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(wf))
    monkeypatch.setenv("S3M_MEDX_SCHEDULING_DB", str(sched))
    monkeypatch.setenv("S3M_MEDX_ME_DB", str(me_db))
    monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", str(tmp_path / "th.db"))
    monkeypatch.setenv("MEDX_TELEHEALTH_FAKE_MEDIA", "1")
    from src.medical.me.store import clear_patient_me_store_cache
    from src.medical.workflow.db import get_medx_workflow_connection, reset_connection_cache

    reset_connection_cache()
    reset_scheduling_service_cache()
    clear_patient_me_store_cache()
    reset_demo_database(db_path=wf)
    seeded = seed_demo_workflow(db_path=wf)
    demo_patient = seeded["patient_id"]

    conn = get_medx_workflow_connection()
    conn.execute(
        "INSERT INTO medx_patient (patient_id, display_name, synthetic_seed) VALUES (?, ?, ?);",
        (OTHER_PATIENT, "Other Synthetic Patient", 99),
    )
    conn.commit()

    upsert_verified_binding(
        binding_id="binding-other-patient",
        tenant_id="synthetic-tenant-a",
        actor_id="synthetic-patient-other",
        patient_id=OTHER_PATIENT,
        verified_at="2026-01-01T00:00:00+00:00",
    )
    seed_me_demo_data(patient_id=demo_patient, tenant_id="synthetic-tenant-a")
    seed_me_demo_data(patient_id=OTHER_PATIENT, tenant_id="synthetic-tenant-a")

    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def test_cross_patient_appointments_empty(cross_client: TestClient) -> None:
    demo = cross_client.get(
        "/api/medx/me/appointments",
        params={"when": "upcoming"},
        headers=PATIENT_HEADERS,
    ).json()
    demo_ids = {i["appointment_id"] for i in demo["items"]}

    other_headers = {
        "X-Medx-Fixture-Actor": "synthetic-patient-other",
        "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
    }
    other = cross_client.get(
        "/api/medx/me/appointments",
        params={"when": "upcoming"},
        headers=other_headers,
    ).json()
    other_ids = {i["appointment_id"] for i in other["items"]}
    assert demo_ids.isdisjoint(other_ids)
