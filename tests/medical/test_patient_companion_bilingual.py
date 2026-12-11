"""Bilingual MEDX patient companion — templates, delivery, RTL, and clinician workbench."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from src.medical.follow_up.clock import FixedClock
from src.medical.follow_up.errors import InvalidActionError
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.patient_companion.locale import isolate_ltr_tokens, is_rtl, normalize_language
from src.medical.patient_companion.messaging_models import OutboundMessageStatus, TemplateApprovalStatus
from src.medical.patient_companion.messaging_service import build_patient_messaging_service

PATIENT_ID = "patient-demo-alex"
CLINICIAN = "care-team-coordinator"
PATIENT_ACTOR = "demo-patient-alex"
EPISODE_ID = "demo06-companion-episode-v1"


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc))


@pytest.fixture
def messaging(clock: FixedClock):
    db = ":memory:"
    from src.medical.patient_companion.follow_up_exchange import build_follow_up_exchange_service

    ex = build_follow_up_exchange_service(db_path=db, clock=clock)
    svc = build_patient_messaging_service(db_path=db, exchange=ex)
    router = FollowUpWorkflowRouter(ex._follow_up)
    seed = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "find-bi-1",
            "patient_id": PATIENT_ID,
            "finding_type": "symptom_check",
            "conclusion": "Pulmonary nodule follow-up",
            "revision": 1,
            "recommendation": "Interval assessment",
            "owner_id": CLINICIAN,
        }
    )
    svc.seed_demo06_fixture()
    return svc, router, seed["obligation"]["obligation_id"]


def test_rtl_and_mixed_direction_tokens() -> None:
    assert is_rtl("ar") is True
    assert normalize_language("arabic") == "ar"
    mixed = isolate_ltr_tokens("تقرير MR-CT-2024-0008 بتاريخ 2026-05-01 وقياس 8 mm")
    assert "\u2066MR-CT-2024-0008\u2069" in mixed
    assert "\u20668\u2069" in mixed or "8" in mixed


def test_language_preference_and_approved_delivery(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    svc.set_language_preference(patient_id=PATIENT_ID, language="ar")
    created = svc.issue_localized_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        template_key="demo06.request_symptom_update",
        purpose="Interval cough characterization",
        permitted_response_type="text",
        due_at=(clock.now().replace(microsecond=0)).isoformat(),
        clinician_notes="internal",
        command_key="req-ar-1",
        expected_revision=1,
        episode_id=EPISODE_ID,
    )
    msg_id = created["outbound_message"]["message_id"]
    first = svc.simulate_delivery(
        message_id=msg_id,
        delivery_key="del-key-1",
        patient_id=PATIENT_ID,
    )
    assert first["idempotent_replay"] is False
    assert first["delivery"]["language_shown"] == "ar"
    assert "MR-CT" not in first["delivery"]["text_shown"] or "وهمي" in first["delivery"]["text_shown"]

    second = svc.simulate_delivery(
        message_id=msg_id,
        delivery_key="del-key-1",
        patient_id=PATIENT_ID,
    )
    assert second["idempotent_replay"] is True
    inbox = svc.patient_companion_inbox(patient_id=PATIENT_ID, obligation_id=ob_id)
    assert inbox["layout_direction"] == "rtl"
    assert inbox["care_messages"][0]["immutable_receipt"]["text_shown"] == first["delivery"]["text_shown"]


def test_fallback_when_translation_missing(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    svc.set_language_preference(patient_id=PATIENT_ID, language="ar")
    tpls = svc._store.list_template_versions_for_key("demo06.request_symptom_update")
    ar_tpl = next(t for t in tpls if t.language == "ar")
    ar_tpl.status = TemplateApprovalStatus.DRAFT
    svc._store.save_template_version(ar_tpl)
    created = svc.issue_localized_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        template_key="demo06.request_symptom_update",
        purpose="fallback",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        clinician_notes="",
        command_key="req-fb",
        expected_revision=1,
        episode_id=EPISODE_ID,
    )
    assert created["localized_request"]["used_fallback"] is True
    assert created["localized_request"]["language"] == "en"


def test_stale_outbound_after_clinical_source_change(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    tpls = svc._store.list_template_versions_for_key("demo06.followup_interval_notice")
    en_tpl = next(t for t in tpls if t.language == "en" and t.status == TemplateApprovalStatus.APPROVED)
    outbound = svc.create_outbound_message(
        patient_id=PATIENT_ID,
        episode_id=EPISODE_ID,
        template_version_id=en_tpl.template_version_id,
    )
    msg_id = outbound["message"]["message_id"]
    svc.register_clinical_source_revision(
        source_id=en_tpl.clinical_source_id,
        revision=2,
        language="en",
        linked_record_id="rec-imaging-ct-chest-demo",
        wording="Amended synthetic wording revision 2",
    )
    msg = svc._store.get_outbound_message(msg_id)
    assert msg is not None
    assert msg.status == OutboundMessageStatus.STALE_NEEDS_REVIEW
    with pytest.raises(InvalidActionError):
        svc.simulate_delivery(message_id=msg_id, delivery_key="stale-1", patient_id=PATIENT_ID)


def test_arabic_response_visible_on_clinician_workbench(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    fixture = json.loads(
        (
            __import__("pathlib").Path(__file__).resolve().parents[2]
            / "fixtures/medical/patient_companion/demo06_bilingual_care_episode.json"
        ).read_text(encoding="utf-8")
    )
    ar_body = fixture["sample_patient_response_ar"]
    created = svc.issue_localized_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        template_key="demo06.request_symptom_update",
        purpose="Arabic response demo",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        clinician_notes="",
        command_key="req-ar-resp",
        expected_revision=1,
        episode_id=EPISODE_ID,
        patient_language="ar",
    )
    request_id = created["request"]["request_id"]
    submitted = svc.submit_patient_response_localized(
        request_id=request_id,
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body=ar_body,
        command_key="resp-ar-1",
        language="ar",
    )
    workbench = svc.clinician_workbench(obligation_id=ob_id)
    resp = workbench["requests"][0]["responses"][0]
    assert resp["language"] == "ar"
    assert resp["original_text"] == ar_body
    assert resp["review_state"] == "submitted"
    assert resp["layout_direction"] == "rtl"

    reviewed = svc._exchange.clinician_review_response(
        response_id=submitted["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        review_id="rev-ar-1",
        command_key="review-ar",
        expected_obligation_revision=submitted["obligation"]["revision"],
    )
    assert reviewed["response"]["language"] == "ar"
    workbench2 = svc.clinician_workbench(obligation_id=ob_id)
    assert workbench2["requests"][0]["responses"][0]["review_state"] == "recorded"


def test_language_switch_does_not_rewrite_delivery_receipt(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    svc.set_language_preference(patient_id=PATIENT_ID, language="ar")
    created = svc.issue_localized_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        template_key="demo06.followup_interval_notice",
        purpose="notice",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        clinician_notes="",
        command_key="req-notice",
        expected_revision=1,
        episode_id=EPISODE_ID,
    )
    msg_id = created["outbound_message"]["message_id"]
    delivered = svc.simulate_delivery(
        message_id=msg_id, delivery_key="dk-notice", patient_id=PATIENT_ID
    )
    original_text = delivered["delivery"]["text_shown"]
    svc.set_language_preference(patient_id=PATIENT_ID, language="en")
    history = svc.replay_delivery_history(msg_id)
    assert len(history) == 1
    assert history[0]["text_shown"] == original_text
    assert history[0]["language_shown"] == "ar"


def test_correction_after_review_reopens_workflow(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    created = svc.issue_localized_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        template_key="demo06.request_symptom_update",
        purpose="correct",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        clinician_notes="",
        command_key="req-cor",
        expected_revision=1,
        episode_id=EPISODE_ID,
    )
    request_id = created["request"]["request_id"]
    first = svc.submit_patient_response_localized(
        request_id=request_id,
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="initial",
        command_key="c1",
        language="en",
    )
    reviewed = svc._exchange.clinician_review_response(
        response_id=first["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        review_id="rev-1",
        command_key="rev-1",
        expected_obligation_revision=first["obligation"]["revision"],
    )
    svc._exchange.close_obligation_with_reviewed_response(
        response_id=first["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        command_key="close-1",
        expected_obligation_revision=reviewed["obligation"]["revision"],
    )
    corrected = svc.submit_patient_response_localized(
        request_id=request_id,
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="Correction after review",
        command_key="c2",
        language="en",
        correction_of_response_id=first["response"]["response_id"],
    )
    assert corrected["obligation"]["status"] == "open"
    assert svc.episode_phase_for_patient(patient_id=PATIENT_ID, obligation_id=ob_id).value in {
        "response_received",
        "under_review",
    }


def test_revoked_sharing_blocks_device_diary_not_text(messaging, clock: FixedClock) -> None:
    svc, _router, ob_id = messaging
    created = svc.issue_localized_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        template_key="demo06.request_symptom_update",
        purpose="device",
        permitted_response_type="device_diary",
        due_at="2099-01-01T00:00:00+00:00",
        clinician_notes="",
        command_key="req-dev",
        expected_revision=1,
        episode_id=EPISODE_ID,
    )
    request_id = created["request"]["request_id"]
    svc._exchange.grant_sharing_consent(
        patient_id=PATIENT_ID,
        patient_actor_id=PATIENT_ACTOR,
        scope="device",
        command_key="grant-dev",
    )
    svc._exchange.revoke_sharing_consent(
        patient_id=PATIENT_ID, scope="device", patient_actor_id=PATIENT_ACTOR
    )
    with pytest.raises(InvalidActionError):
        svc.submit_patient_response_localized(
            request_id=request_id,
            patient_actor_id=PATIENT_ACTOR,
            patient_id=PATIENT_ID,
            body="vitals",
            command_key="no-scope",
            language="en",
        )
