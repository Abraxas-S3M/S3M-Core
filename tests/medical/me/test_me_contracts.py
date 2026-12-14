"""MX-54 /me API contracts — binding scope, drafts, and aggregations."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient

from src.medical.patient_companion.constants import DEMO_PATIENT_ACTOR_ID
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow

PATIENT_HEADERS = {
    "X-Medx-Fixture-Actor": DEMO_PATIENT_ACTOR_ID,
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
ME_PREFIX = "/api/medx/me"

ME_PROFILE_SCHEMA = {
    "type": "object",
    "required": [
        "synthetic",
        "execution_enabled",
        "draft_notice",
        "binding_id",
        "patient",
        "language_preference",
        "layout_direction",
    ],
    "properties": {
        "synthetic": {"const": True},
        "execution_enabled": {"const": False},
        "patient": {
            "type": "object",
            "required": ["id", "display_name", "mrn"],
        },
    },
}


@pytest.fixture()
def me_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    wf = tmp_path / "wf.db"
    sched = tmp_path / "sched.db"
    me_db = tmp_path / "me.db"
    th_db = tmp_path / "th.db"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(wf))
    monkeypatch.setenv("S3M_MEDX_SCHEDULING_DB", str(sched))
    monkeypatch.setenv("S3M_MEDX_ME_DB", str(me_db))
    monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", str(th_db))
    monkeypatch.setenv("MEDX_TELEHEALTH_FAKE_MEDIA", "1")
    from src.medical.me.store import clear_patient_me_store_cache
    from src.medical.scheduling.service import reset_scheduling_service_cache
    from src.medical.telehealth.service import clear_telehealth_service_cache
    from src.medical.workflow.db import reset_connection_cache

    reset_connection_cache()
    reset_scheduling_service_cache()
    clear_telehealth_service_cache()
    clear_patient_me_store_cache()
    reset_demo_database(db_path=wf)
    seed_demo_workflow(db_path=wf)

    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def test_me_profile_binding_scoped(me_client: TestClient) -> None:
    resp = me_client.get(ME_PREFIX, headers=PATIENT_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    jsonschema.validate(body, ME_PROFILE_SCHEMA)
    assert "DRAFT" in body["draft_notice"]
    session = me_client.get(
        "/api/medx/workflow/patient-companion/demo/session", headers=PATIENT_HEADERS
    ).json()
    assert body["patient"]["id"] == session["patient_id"]
    assert body["binding_id"] == session["binding_id"]


def test_me_appointments_upcoming_can_join_telehealth(me_client: TestClient) -> None:
    up = me_client.get(f"{ME_PREFIX}/appointments", params={"when": "upcoming"}, headers=PATIENT_HEADERS)
    assert up.status_code == 200
    items = up.json()["items"]
    tele = [i for i in items if i["channel"] == "telehealth"]
    assert tele, "expected seeded telehealth appointment"
    assert tele[0]["visit_id"]
    assert tele[0]["can_join"] is True

    past = me_client.get(f"{ME_PREFIX}/appointments", params={"when": "past"}, headers=PATIENT_HEADERS)
    assert past.status_code == 200
    assert any(i["channel"] == "clinic" for i in past.json()["items"])


def test_released_excludes_draft_sources(me_client: TestClient) -> None:
    resp = me_client.get(f"{ME_PREFIX}/released", headers=PATIENT_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["synthetic"] is True
    assert len(body["items"]) >= 1
    kinds = {i["kind"] for i in body["items"]}
    assert "health_report" in kinds
    sources = {e["source"] for e in body["excluded_sources"]}
    assert "workflow_finding_draft" in sources
    assert "med_rec_unreconciled" in sources


def test_medications_suppresses_draft_lines(me_client: TestClient) -> None:
    resp = me_client.get(f"{ME_PREFIX}/medications", headers=PATIENT_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["unreconciled_draft_count"] >= 1
    assert all(item["status"] != "draft" for item in body["items"])
    assert all(item["is_clinical_decision"] is False for item in body["items"])


def test_released_kind_filter(me_client: TestClient) -> None:
    ok = me_client.get(
        f"{ME_PREFIX}/released", params={"kind": "health_report"}, headers=PATIENT_HEADERS
    )
    assert ok.status_code == 200
    assert all(i["kind"] == "health_report" for i in ok.json()["items"])
    bad = me_client.get(f"{ME_PREFIX}/released", params={"kind": "not_a_kind"}, headers=PATIENT_HEADERS)
    assert bad.status_code == 422
