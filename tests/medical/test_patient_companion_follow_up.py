"""Patient companion two-way follow-up exchange — synthetic MEDX demo scenarios."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.medical.follow_up.clock import FixedClock
from src.medical.follow_up.errors import (
    DuplicateResponseError,
    ExpiredRequestError,
    IdempotencyConflictError,
    InvalidActionError,
    WithdrawnRequestError,
)
from src.medical.follow_up.models import ImpactKind, ObligationStatus
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.patient_companion.follow_up_exchange import build_follow_up_exchange_service
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

FIXTURE_ACTOR_HEADER = "X-Medx-Fixture-Actor"
FIXTURE_TOKEN_HEADER = "X-Medx-Fixture-Token"

PATIENT_ID = "patient-demo-alex"
CLINICIAN = "care-team-coordinator"
PATIENT_ACTOR = "demo-patient-alex"


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc))


@pytest.fixture
def stack(clock: FixedClock):
    svc = build_follow_up_exchange_service(db_path=":memory:", clock=clock)
    router = FollowUpWorkflowRouter(svc._follow_up)
    return svc, router


def _seed_obligation(router: FollowUpWorkflowRouter, patient: str = PATIENT_ID) -> dict:
    return router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "find-pc-1",
            "patient_id": patient,
            "finding_type": "symptom_check",
            "conclusion": "Persistent cough",
            "revision": 1,
            "recommendation": "Patient-reported symptom follow-up",
            "owner_id": CLINICIAN,
        }
    )


def test_full_exchange_closure_and_states(stack, clock: FixedClock) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    due = (clock.now().replace(microsecond=0)).isoformat()
    created = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="Interval symptom update for cough",
        patient_visible_wording="Please describe cough changes since your last visit.",
        permitted_response_type="text",
        due_at=due,
        clinician_notes="Internal: rule out hemoptysis",
        command_key="req-1",
        expected_revision=1,
    )
    request_id = created["request"]["request_id"]
    home_before = svc.patient_home(PATIENT_ID)
    assert home_before["information_requests"][0]["request"]["patient_phase"] == "received"
    assert "clinician_notes" not in home_before["information_requests"][0]["request"]

    submitted = svc.submit_patient_response(
        request_id=request_id,
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="Cough improved; no blood.",
        command_key="resp-1",
    )
    assert submitted["obligation"]["status"] == ObligationStatus.OPEN.value
    home_mid = svc.patient_home(PATIENT_ID)
    assert home_mid["information_requests"][0]["request"]["patient_phase"] == "under_review"

    reviewed = svc.clinician_review_response(
        response_id=submitted["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        review_id="rev-pc-1",
        command_key="review-1",
        expected_obligation_revision=submitted["obligation"]["revision"],
        internal_notes="consistent with plan",
    )
    assert reviewed["obligation_still_open"] is True
    home_after = svc.patient_home(PATIENT_ID)
    assert home_after["information_requests"][0]["request"]["patient_phase"] == "recorded"

    closed = svc.close_obligation_with_reviewed_response(
        response_id=submitted["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        command_key="close-pc-1",
        expected_obligation_revision=reviewed["obligation"]["revision"],
    )
    assert closed["obligation"]["status"] == ObligationStatus.CLOSED.value


def test_duplicate_response_blocked(stack) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="dup test",
        patient_visible_wording="Please respond once.",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-dup",
        expected_revision=1,
    )
    svc.submit_patient_response(
        request_id=req["request"]["request_id"],
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="first",
        command_key="r1",
    )
    with pytest.raises(DuplicateResponseError):
        svc.submit_patient_response(
            request_id=req["request"]["request_id"],
            patient_actor_id=PATIENT_ACTOR,
            patient_id=PATIENT_ID,
            body="second",
            command_key="r2",
        )


def test_idempotent_response_replay(stack) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="idem",
        patient_visible_wording="Once",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-idem",
        expected_revision=1,
    )
    first = svc.submit_patient_response(
        request_id=req["request"]["request_id"],
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="same",
        command_key="same-key",
    )
    second = svc.submit_patient_response(
        request_id=req["request"]["request_id"],
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="same",
        command_key="same-key",
    )
    assert first["response"]["response_id"] == second["response"]["response_id"]


def test_wrong_recipient_patient(stack) -> None:
    svc, router = stack
    seeded = _seed_obligation(router, patient="patient-other")
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="wrong",
        patient_visible_wording="Other patient request",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-wrong",
        expected_revision=1,
    )
    with pytest.raises(InvalidActionError):
        svc.submit_patient_response(
            request_id=req["request"]["request_id"],
            patient_actor_id=PATIENT_ACTOR,
            patient_id=PATIENT_ID,
            body="nope",
            command_key="rw",
        )


def test_expired_request(stack, clock: FixedClock) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    past_due = (clock.now().replace(microsecond=0)).isoformat()
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="late",
        patient_visible_wording="Late",
        permitted_response_type="text",
        due_at=past_due,
        command_key="req-exp",
        expected_revision=1,
    )
    clock.advance_seconds(3600 * 100)
    with pytest.raises(ExpiredRequestError):
        svc.submit_patient_response(
            request_id=req["request"]["request_id"],
            patient_actor_id=PATIENT_ACTOR,
            patient_id=PATIENT_ID,
            body="too late",
            command_key="late",
        )


def test_withdraw_blocks_response(stack) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="withdraw",
        patient_visible_wording="May withdraw",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-wd",
        expected_revision=1,
    )
    wd = svc.withdraw_information_request(
        request_id=req["request"]["request_id"],
        actor_id=CLINICIAN,
        command_key="wd-1",
        expected_revision=req["obligation"]["revision"],
    )
    with pytest.raises(WithdrawnRequestError):
        svc.submit_patient_response(
            request_id=req["request"]["request_id"],
            patient_actor_id=PATIENT_ACTOR,
            patient_id=PATIENT_ID,
            body="after withdraw",
            command_key="after",
        )
    assert wd["request"]["status"] == "withdrawn"


def test_correction_reopens_obligation(stack) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="correct",
        patient_visible_wording="Symptom log",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-cor",
        expected_revision=1,
    )
    first = svc.submit_patient_response(
        request_id=req["request"]["request_id"],
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="no hemoptysis",
        command_key="c1",
    )
    reviewed = svc.clinician_review_response(
        response_id=first["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        review_id="rev-a",
        command_key="rev-a",
        expected_obligation_revision=first["obligation"]["revision"],
    )
    svc.close_obligation_with_reviewed_response(
        response_id=first["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        command_key="close-a",
        expected_obligation_revision=reviewed["obligation"]["revision"],
    )
    corrected = svc.submit_patient_response(
        request_id=req["request"]["request_id"],
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="Correction: had brief blood-streaked sputum yesterday",
        command_key="c2",
        correction_of_response_id=first["response"]["response_id"],
    )
    assert corrected["obligation"]["status"] == "open"
    assert corrected["obligation"].get("reopen_kind") == "closure_invalidated"
    reviewed2 = svc.clinician_review_response(
        response_id=corrected["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        review_id="rev-b",
        command_key="rev-b",
        expected_obligation_revision=corrected["obligation"]["revision"],
    )
    svc.close_obligation_with_reviewed_response(
        response_id=corrected["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        command_key="close-b",
        expected_obligation_revision=reviewed2["obligation"]["revision"],
    )
    bundle = svc.clinician_bundle_for_obligation(ob_id)
    assert bundle["requests"][0]["reconsideration_required"] is True
    assert len(bundle["obligation"].get("prior_closure_snapshots") or []) >= 1
    old_resp = svc._repo.get_response(first["response"]["response_id"])
    new_resp = svc._repo.get_response(corrected["response"]["response_id"])
    assert old_resp is not None and old_resp.status.value == "superseded"
    assert new_resp is not None and new_resp.prior_review_snapshots == []


def test_sharing_consent_device_diary(stack) -> None:
    svc, router = stack
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="wearable",
        patient_visible_wording="Share device diary",
        permitted_response_type="device_diary",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-dev",
        expected_revision=1,
    )
    with pytest.raises(InvalidActionError):
        svc.submit_patient_response(
            request_id=req["request"]["request_id"],
            patient_actor_id=PATIENT_ACTOR,
            patient_id=PATIENT_ID,
            body="vitals dump",
            command_key="no-consent",
        )
    svc.grant_sharing_consent(
        patient_id=PATIENT_ID,
        patient_actor_id=PATIENT_ACTOR,
        scope="device",
        command_key="grant-1",
    )
    ok = svc.submit_patient_response(
        request_id=req["request"]["request_id"],
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="SpO2 stable overnight (synthetic)",
        command_key="with-consent",
    )
    assert ok["response"]["response_revision"] == 1
    svc.revoke_sharing_consent(patient_id=PATIENT_ID, scope="device", patient_actor_id=PATIENT_ACTOR)
    home = svc.patient_home(PATIENT_ID)
    assert any(g["scope"] == "device" and not g["active"] for g in home["sharing_consents"])


def test_process_restart_same_db_path(tmp_path) -> None:
    db = str(tmp_path / "pc.db")
    clock = FixedClock(datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc))
    svc1 = build_follow_up_exchange_service(db_path=db, clock=clock)
    router = FollowUpWorkflowRouter(svc1._follow_up)
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    req = svc1.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="restart",
        patient_visible_wording="Persist",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        command_key="req-restart",
        expected_revision=1,
    )
    svc2 = build_follow_up_exchange_service(db_path=db, clock=clock)
    home = svc2.patient_home(PATIENT_ID)
    assert home["information_requests"][0]["request"]["request_id"] == req["request"]["request_id"]


def test_demo_http_patient_companion(monkeypatch) -> None:
    import os

    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    root = os.environ.get("TMPDIR", "/tmp")
    db = f"{root}/medx_pc_demo.db"
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", db)

    from src.medical.follow_up.service import get_follow_up_inbox_service
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.demo_app import create_medx_demo_app

    get_follow_up_inbox_service.cache_clear()
    get_follow_up_exchange_service.cache_clear()

    client = TestClient(create_medx_demo_app())
    headers = {
        FIXTURE_ACTOR_HEADER: CLINICIAN,
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    patient_headers = {
        FIXTURE_ACTOR_HEADER: PATIENT_ACTOR,
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }

    stack = build_follow_up_exchange_service(db_path=db)
    router = FollowUpWorkflowRouter(stack._follow_up)
    seeded = _seed_obligation(router)
    ob_id = seeded["obligation"]["obligation_id"]
    create = client.post(
        "/api/medx/workflow/demo/patient-companion/follow-up/requests",
        headers=headers,
        json={
            "obligation_id": ob_id,
            "purpose": "http demo",
            "patient_visible_wording": "How is your cough?",
            "permitted_response_type": "text",
            "due_at": "2099-06-01T00:00:00+00:00",
            "command_key": "http-req",
            "expected_revision": 1,
        },
    )
    assert create.status_code == 200, create.text
    request_id = create.json()["request"]["request_id"]
    home = client.get(
        f"/api/medx/workflow/demo/patient-companion/follow-up/home?patient_id={PATIENT_ID}",
        headers=patient_headers,
    )
    assert home.status_code == 200
    assert home.json()["information_requests"][0]["request"]["patient_phase"] == "received"
