"""MX-11 telehealth — lifecycle, media, compliance, consent, and pre-visit brief."""

from __future__ import annotations

import os
import tempfile
import time
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.evidence_twin.fixtures import INTERNAL_PATIENT_VERIFIED, TENANT_ALPHA
from src.medical.platform_hooks import clear_i18n_cache, grant_consent
from src.medical.telehealth.compliance_rules import clear_rules_cache, evaluate_compliance
from src.medical.telehealth.media import FakeMediaProvider, scoped_room_name
from src.medical.telehealth.models import VisitStatus, VisitType
from src.medical.telehealth.service import (
    RecordingConsentError,
    TelehealthService,
    clear_telehealth_service_cache,
)
from src.medical.telehealth.store import TelehealthStore
from src.medical.telehealth.visits import VisitLifecycleError, VisitManager
from src.medical.workflow.demo_app import create_medx_demo_app


@pytest.fixture()
def telehealth_env(monkeypatch: pytest.MonkeyPatch) -> Generator[TelehealthService, None, None]:
    clear_telehealth_service_cache()
    clear_rules_cache()
    clear_i18n_cache()
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "telehealth.db")
        audit = os.path.join(tmp, "audit.db")
        consent = os.path.join(tmp, "consent.db")
        monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", db)
        monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", audit)
        monkeypatch.setenv("S3M_MEDX_CONSENT_DB", consent)
        monkeypatch.setenv("MEDX_TELEHEALTH_FAKE_MEDIA", "1")
        clear_telehealth_service_cache()
        store = TelehealthStore(":memory:")
        svc = TelehealthService(store=store)
        yield svc
        clear_telehealth_service_cache()


def test_visit_lifecycle_transitions(telehealth_env: TelehealthService) -> None:
    mgr = VisitManager(telehealth_env._store)  # noqa: SLF001
    visit = mgr.request_visit(
        tenant_id="t1",
        patient_id="p1",
        clinician_id="c1",
        visit_type=VisitType.VIDEO,
        pet_fact_refs=["pet-fact-1"],
    )
    assert visit.status == VisitStatus.REQUESTED
    visit = mgr.transition(visit.visit_id, VisitStatus.SCHEDULED, scheduled_at=visit.created_at)
    visit = mgr.transition(visit.visit_id, VisitStatus.CHECKED_IN)
    visit = mgr.transition(visit.visit_id, VisitStatus.IN_PROGRESS)
    visit = mgr.transition(visit.visit_id, VisitStatus.COMPLETED)
    assert visit.status == VisitStatus.COMPLETED
    with pytest.raises(VisitLifecycleError):
        mgr.transition(visit.visit_id, VisitStatus.SCHEDULED)


def test_room_scoping_and_token_ttl(telehealth_env: TelehealthService) -> None:
    provider = FakeMediaProvider()
    room_a = scoped_room_name(tenant_id="tenant-a", visit_id="visit-1")
    room_b = scoped_room_name(tenant_id="tenant-b", visit_id="visit-1")
    assert room_a != room_b
    token = provider.issue_join_token(room_name=room_a, participant_identity="clinician", ttl_seconds=120)
    assert token.room_name == room_a
    assert token.ttl_seconds == 120
    assert token.expires_at >= int(time.time()) + 110


def test_compliance_rule_date_boundaries() -> None:
    clear_rules_cache()
    ctx_block = {
        "controlled_substance": True,
        "patient_identity_verified": False,
        "prescriber_physically_in_us": True,
        "electronic_prescribing_only": True,
    }
    before = evaluate_compliance(
        evaluation_date="2026-12-31",
        visit_type=VisitType.AUDIO_ONLY,
        context=ctx_block,
    )
    assert not any(r.rule_id == "dea_two_way_av_controlled" for r in before)
    on_effective = evaluate_compliance(
        evaluation_date="2027-01-01",
        visit_type=VisitType.AUDIO_ONLY,
        context=ctx_block,
    )
    blocked = [r for r in on_effective if r.rule_id == "dea_two_way_av_controlled"]
    assert blocked and blocked[0].outcome.value == "block"
    temp = evaluate_compliance(
        evaluation_date="2027-08-15",
        visit_type=VisitType.VIDEO,
        context={
            "controlled_substance": True,
            "patient_identity_verified": True,
            "prescriber_physically_in_us": True,
            "electronic_prescribing_only": True,
            "dea_special_registration_applicant": True,
        },
    )
    assert any(r.rule_id == "dea_temp_registration_applicant" for r in temp)
    after_temp = evaluate_compliance(
        evaluation_date="2027-08-16",
        visit_type=VisitType.VIDEO,
        context={"dea_special_registration_applicant": True},
    )
    assert not any(r.rule_id == "dea_temp_registration_applicant" for r in after_temp)


def test_recording_requires_consent(telehealth_env: TelehealthService) -> None:
    mgr = VisitManager(telehealth_env._store)  # noqa: SLF001
    visit = mgr.request_visit(
        tenant_id="tenant-x",
        patient_id="patient-x",
        clinician_id="clinician-x",
        visit_type=VisitType.VIDEO,
    )
    with pytest.raises(RecordingConsentError):
        telehealth_env.start_recording(
            visit.visit_id, tenant_id="tenant-x", patient_id="patient-x"
        )
    grant_consent(
        tenant_id="tenant-x",
        subject_id="patient-x",
        category="recording",
        purpose="treatment",
    )
    result = telehealth_env.start_recording(
        visit.visit_id, tenant_id="tenant-x", patient_id="patient-x"
    )
    assert result["recording_enabled"] is True


def test_previsit_brief_draft_label_and_citations(telehealth_env: TelehealthService) -> None:
    mgr = VisitManager(telehealth_env._store)  # noqa: SLF001
    visit = mgr.request_visit(
        tenant_id="t1",
        patient_id="p1",
        clinician_id="c1",
        visit_type=VisitType.VIDEO,
        pet_fact_refs=["urn:medx:synthetic:fact:001", "urn:medx:synthetic:fact:002"],
    )
    telehealth_env._previsit.save_questionnaire(visit.visit_id, {"symptoms": "synthetic cough"})  # noqa: SLF001
    brief = telehealth_env._previsit.draft_visit_brief(visit)  # noqa: SLF001
    assert brief.label == "DRAFT — clinician review required"
    assert "DRAFT" in brief.summary
    assert len(brief.citations) >= 2


def test_api_recording_route_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", os.path.join(tmp, "th.db"))
        monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", os.path.join(tmp, "audit.db"))
        monkeypatch.setenv("S3M_MEDX_CONSENT_DB", os.path.join(tmp, "consent.db"))
        monkeypatch.setenv("MEDX_TELEHEALTH_FAKE_MEDIA", "1")
        clear_telehealth_service_cache()
        app = create_medx_demo_app()
        client = TestClient(app)
        launch = client.post(
            "/api/medx/workflow/telehealth/visits/launch-from-pet",
            json={
                "tenant_id": TENANT_ALPHA,
                "patient_id": "syn-patient-1",
                "clinician_id": "dr-syn",
                "visit_type": "video",
                "pet_patient_id": INTERNAL_PATIENT_VERIFIED,
                "pet_fact_refs": ["fact-a"],
                "evaluation_date": "2026-12-31",
            },
        )
        assert launch.status_code == 200
        visit_id = launch.json()["visit"]["visit_id"]
        denied = client.post(
            f"/api/medx/workflow/telehealth/visits/{visit_id}/recording/start",
            params={"tenant_id": TENANT_ALPHA, "patient_id": "syn-patient-1"},
        )
        assert denied.status_code == 403
        client.post(
            "/api/medx/workflow/telehealth/consent/grant",
            json={
                "tenant_id": TENANT_ALPHA,
                "subject_id": "syn-patient-1",
                "category": "recording",
                "purpose": "treatment",
            },
        )
        allowed = client.post(
            f"/api/medx/workflow/telehealth/visits/{visit_id}/recording/start",
            params={"tenant_id": TENANT_ALPHA, "patient_id": "syn-patient-1"},
        )
        assert allowed.status_code == 200
        clear_telehealth_service_cache()
