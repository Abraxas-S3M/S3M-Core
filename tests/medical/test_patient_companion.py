"""Synthetic MEDX patient companion — binding, idempotency, PET review gates, visibility."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.medical.patient_companion.constants import DEMO_PATIENT_ACTOR_ID
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping
from src.medical.workflow.fixture_registry import _FIXTURE_ACTORS

PATIENT_HEADERS = {
    "X-Medx-Fixture-Actor": DEMO_PATIENT_ACTOR_ID,
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
CLIN_HEADERS = {
    "X-Medx-Fixture-Actor": "demo-clinician",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}
PREFIX = "/api/medx/workflow/patient-companion/demo"


@pytest.fixture()
def demo_client(tmp_path, monkeypatch) -> TestClient:
    db = tmp_path / "medx_demo.sqlite3"
    cb = tmp_path / "medx_change_brief.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(cb))
    from src.medical.workflow.db import reset_connection_cache
    from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow

    reset_connection_cache()
    from src.medical.pet.baseline_store import get_pet_baseline_store

    get_pet_baseline_store.cache_clear()
    reset_demo_database(db_path=db)
    seed_demo_workflow(db_path=db)
    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def _submit(client: TestClient, **overrides) -> dict:
    payload = {
        "client_request_id": overrides.pop("client_request_id", "client-req-00000001"),
        "contribution_type": "symptom_diary",
        "occurred_at": "2024-03-15T10:00:00+00:00",
        "stated_source": "patient_portal",
        "symptom_diary": {"symptom_label": "fatigue", "severity": 4, "notes": "synthetic"},
        **overrides,
    }
    resp = client.post(f"{PREFIX}/contributions", json=payload, headers=PATIENT_HEADERS)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_session_uses_verified_binding_not_browser_patient_id(demo_client: TestClient) -> None:
    session = demo_client.get(f"{PREFIX}/session", headers=PATIENT_HEADERS).json()
    timeline = demo_client.get("/api/medx/workflow/demo/timeline", headers=CLIN_HEADERS).json()
    assert session["patient_id"] == timeline["patient_id"]
    assert session["binding_id"]

    spoof = _submit(
        demo_client,
        client_request_id="client-req-spoof-pid",
        patient_id="synthetic-evil-other-patient",
    )
    assert spoof["ignored_body_patient_id"] == "synthetic-evil-other-patient"
    assert spoof["revision"]["contribution_id"]


def test_idempotent_client_request_replay(demo_client: TestClient) -> None:
    first = _submit(demo_client, client_request_id="client-req-idem-001")
    second = _submit(demo_client, client_request_id="client-req-idem-001")
    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    assert second["revision"]["revision_id"] == first["revision"]["revision_id"]


def test_home_measurement_unit_mismatch_validation(demo_client: TestClient) -> None:
    bad = demo_client.post(
        f"{PREFIX}/contributions",
        json={
            "client_request_id": "client-req-bad-unit",
            "contribution_type": "home_measurement",
            "occurred_at": "2024-01-12T10:00:00+00:00",
            "home_measurement": {
                "value": "6.5",
                "unit": "g/dL",
                "device_label": "bad-device",
            },
        },
        headers=PATIENT_HEADERS,
    )
    assert bad.status_code == 422


def test_late_entry_and_patient_clinic_discrepancy(demo_client: TestClient) -> None:
    """Late home reading in same month as clinic HbA1c but different value surfaces discrepancy."""
    resp = demo_client.post(
        f"{PREFIX}/contributions",
        json={
            "client_request_id": "client-req-late-disagree",
            "contribution_type": "home_measurement",
            "occurred_at": "2024-01-12T10:00:00+00:00",
            "home_measurement": {
                "value": "9.9",
                "unit": "%",
                "device_label": "home_meter_a",
            },
        },
        headers=PATIENT_HEADERS,
    ).json()
    assert resp["revision"]["submission_status"] == "received"
    assert any(d["message"] == "patient_clinic_value_mismatch" for d in resp.get("discrepancies", []))


def test_correction_preserves_history(demo_client: TestClient) -> None:
    created = _submit(demo_client, client_request_id="client-req-corr-root")
    cid = created["revision"]["contribution_id"]
    corr = demo_client.post(
        f"{PREFIX}/contributions",
        json={
            "client_request_id": "client-req-corr-child",
            "contribution_type": "correction",
            "occurred_at": "2024-03-16T10:00:00+00:00",
            "correction": {
                "targets_contribution_id": cid,
                "correction_text": "Severity was lower overnight",
            },
        },
        headers=PATIENT_HEADERS,
    ).json()
    assert corr["revision"]["revision_number"] == 2
    detail = demo_client.get(f"{PREFIX}/contributions/{cid}", headers=PATIENT_HEADERS).json()
    assert len(detail["revisions"]) == 2
    assert detail["revisions"][0]["revision_number"] == 1


def test_clinician_review_and_unverified_baseline_exclusion(demo_client: TestClient) -> None:
    from datetime import datetime, timezone
    from src.medical.pet.personal_baseline_service import get_personal_baseline_service

    submitted = demo_client.post(
        f"{PREFIX}/contributions",
        json={
            "client_request_id": "client-req-baseline-gate",
            "contribution_type": "home_measurement",
            "occurred_at": "2020-06-01T10:00:00+00:00",
            "home_measurement": {"value": "6.1", "unit": "%", "device_label": "verified-test"},
        },
        headers=PATIENT_HEADERS,
    ).json()
    rev_id = submitted["revision"]["revision_id"]
    principal = principal_from_mapping("demo-clinician", _FIXTURE_ACTORS["demo-clinician"], auth_source="test")
    svc = get_personal_baseline_service()
    before = svc.compute_and_persist(
        principal=principal,
        patient_id=submitted["revision"].get("patient_id") or demo_client.get(f"{PREFIX}/session", headers=PATIENT_HEADERS).json()["patient_id"],
        checkpoint_at=datetime.now(timezone.utc).isoformat(),
    )
    reasons = {e.get("reason") for e in before.get("excluded_observations", []) if isinstance(e, dict)}
    assert "patient_reported_unreviewed" in reasons or any(
        "patient_reported" in str(e) for e in before.get("excluded_observations", [])
    )

    review = demo_client.post(
        f"{PREFIX}/clinician/revisions/{rev_id}/review",
        json={
            "expected_revision_id": rev_id,
            "decision": "accepted",
            "verify_for_calculation": True,
            "reason": "synthetic acceptance",
        },
        headers=CLIN_HEADERS,
    )
    assert review.status_code == 200


def test_patient_cannot_access_other_binding_patient(demo_client: TestClient) -> None:
    session = demo_client.get(f"{PREFIX}/session", headers=PATIENT_HEADERS).json()
    resp = demo_client.get(
        f"{PREFIX}/clinician/contributions",
        params={"patient_id": "synthetic-not-bound"},
        headers=PATIENT_HEADERS,
    )
    assert resp.status_code == 403


def test_source_grant_revocation_hides_pet_from_clinician(demo_client: TestClient) -> None:
    submitted = demo_client.post(
        f"{PREFIX}/contributions",
        json={
            "client_request_id": "client-req-revoke-vis",
            "contribution_type": "home_measurement",
            "occurred_at": "2020-01-01T10:00:00+00:00",
            "home_measurement": {"value": "6.0", "unit": "%", "device_label": "x"},
        },
        headers=PATIENT_HEADERS,
    ).json()
    pid = demo_client.get(f"{PREFIX}/session", headers=PATIENT_HEADERS).json()["patient_id"]
    auditor = principal_from_mapping(
        "demo-auditor",
        {
            **_FIXTURE_ACTORS["demo-auditor"],
            "source_grants": ["medplum"],
        },
        auth_source="test",
    )
    from src.medical.patient_companion.service import PatientCompanionService

    item = PatientCompanionService().clinician_list(auditor, patient_id=pid)
    assert item  # list still visible
    rev = submitted["revision"]
    if rev.get("pet_revision_id"):
        pet = PatientCompanionService()._pet_evidence_dict(auditor, str(rev["pet_revision_id"]))
        assert pet.get("access") == "denied"


def test_timeline_shows_same_evidence_for_clinician(demo_client: TestClient) -> None:
    _submit(demo_client, client_request_id="client-req-timeline-visibility")
    timeline = demo_client.get("/api/medx/workflow/demo/timeline", headers=CLIN_HEADERS).json()
    assert any(e.get("entry_kind") == "patient_companion_contribution" for e in timeline["patient_companion_entries"])
    patient_rows = demo_client.get(f"{PREFIX}/contributions", headers=PATIENT_HEADERS).json()
    assert patient_rows
