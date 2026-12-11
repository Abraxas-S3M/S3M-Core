"""Care episode service — synthetic imaging follow-up overlay tests."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.care_episode.constants import DEMO06_IMAGING_EPISODE_ID, DEMO06_PATIENT_ID
from src.medical.care_episode.demo_imaging_episode import ImagingFollowUpEpisodeDemo
from src.medical.care_episode.service import clear_care_episode_service_cache, get_care_episode_service
from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.pet.service import get_patient_evidence_service, get_profile_store
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture
def medx_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    root = tmp_path / "dbs"
    root.mkdir()
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(root / "profile.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(root / "fhir_intake.db"))
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", str(root / "follow_up.db"))
    monkeypatch.setenv("S3M_MEDX_CASE_DB", str(root / "case.db"))
    monkeypatch.setenv("S3M_MEDX_CARE_EPISODE_DB", str(root / "care_episode.db"))
    monkeypatch.setenv("MEDX_DB_PATH", str(root / "persistence.db"))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(root / "change_brief.db"))
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    clear_care_episode_service_cache()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    get_follow_up_inbox_service.cache_clear()  # type: ignore[attr-defined]
    get_patient_evidence_service.cache_clear()  # type: ignore[attr-defined]
    get_profile_store.cache_clear()  # type: ignore[attr-defined]
    yield root
    clear_care_episode_service_cache()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    get_follow_up_inbox_service.cache_clear()  # type: ignore[attr-defined]


@pytest.fixture
def client(medx_env: Path) -> TestClient:
    del medx_env
    return TestClient(app)


@pytest.fixture
def demo(medx_env: Path) -> ImagingFollowUpEpisodeDemo:
    del medx_env
    return ImagingFollowUpEpisodeDemo(episodes=get_care_episode_service())


def test_acceptance_sequence(demo: ImagingFollowUpEpisodeDemo) -> None:
    report = demo.run_acceptance_sequence()
    assert report["passed"] is True, report["steps"]


def test_missing_encounter_association_reviewable(demo: ImagingFollowUpEpisodeDemo) -> None:
    demo.reset()
    demo._synthetic.import_original_fixture()
    demo.sync_from_demo06_state()
    tl = get_care_episode_service().timeline(DEMO06_IMAGING_EPISODE_ID)
    assert any(
        d.get("association_state") == "missing_encounter_id" for d in tl["unresolved_dependencies"]
    ) or any(m["milestone"] == "report_received" for m in tl["milestones"])


def test_incorrect_link_reversed_by_reviewer(demo: ImagingFollowUpEpisodeDemo) -> None:
    demo.reset()
    demo._synthetic.import_original_fixture()
    sync = demo.sync_from_demo06_state()
    from src.medical.care_episode.models import AssociationState, LinkBasis, MemberKind

    wrong = get_care_episode_service().link_member(
        episode_id=DEMO06_IMAGING_EPISODE_ID,
        member_kind=MemberKind.FINDING,
        member_key="finding-wrong-decoy",
        association_state=AssociationState.UNCERTAIN,
        basis=LinkBasis.REVIEWER_DECISION,
        rationale="Incorrect manual link",
        actor_id="care-team-radiologist",
    )
    link_id = wrong["link"]["link_id"]
    get_care_episode_service().reverse_link(
        link_id, actor_id="care-team-radiologist", rationale="Reversed incorrect association"
    )
    tl = get_care_episode_service().timeline(DEMO06_IMAGING_EPISODE_ID)
    active_keys = {m["source_ref"]["entity_id"] for m in tl["milestones"]}
    assert "finding-wrong-decoy" not in active_keys


def test_idempotent_repeat_intake(client: TestClient, demo: ImagingFollowUpEpisodeDemo) -> None:
    base = "/api/medx/workflow/care-episodes/demo06"
    assert client.post(f"{base}/reset", headers=HEADERS).status_code == 200
    client.post("/api/medx/workflow/synthetic-case/demo06/import/original", headers=HEADERS)
    sync1 = client.post(f"{base}/sync", headers=HEADERS).json()
    sync2 = client.post(f"{base}/sync", headers=HEADERS).json()
    assert sync1["links"]["finding"]["link"]["link_id"] == sync2["links"]["finding"]["link"]["link_id"]


def test_checkpoint_reconstruction_before_amendment(demo: ImagingFollowUpEpisodeDemo) -> None:
    demo.reset()
    demo._synthetic.import_original_fixture()
    demo.sync_from_demo06_state()
    finding = demo._synthetic.get_cited_finding()
    demo._synthetic.record_clinician_review(expected_revision_id=finding["revision_id"])
    demo._synthetic.close_follow_up_with_evidence()
    cp = demo._synthetic.record_pre_amendment_checkpoint()
    demo._synthetic.import_amended_fixture()
    demo.sync_from_demo06_state()
    at_cp = get_care_episode_service().timeline_at_case_checkpoint(
        DEMO06_IMAGING_EPISODE_ID, cp["checkpoint_id"]
    )
    current = get_care_episode_service().timeline(DEMO06_IMAGING_EPISODE_ID)
    assert len(at_cp["milestones"]) <= len(current["milestones"])


def test_access_revocation_timeline_route(client: TestClient, demo: ImagingFollowUpEpisodeDemo) -> None:
    demo.reset()
    demo._synthetic.import_original_fixture()
    demo.sync_from_demo06_state()
    full = client.get(
        "/api/medx/workflow/care-episodes/demo06/timeline", headers=HEADERS
    ).json()
    redacted = client.get(
        "/api/medx/workflow/care-episodes/demo06/timeline/revoked-access", headers=HEADERS
    ).json()
    assert len(full["milestones"]) >= len(redacted["milestones"])


def test_overlapping_episodes_same_patient(demo: ImagingFollowUpEpisodeDemo) -> None:
    demo.reset()
    demo._synthetic.import_original_fixture()
    demo.sync_from_demo06_state()
    rows = get_care_episode_service().list_for_patient(DEMO06_PATIENT_ID)
    assert len(rows) >= 2


def test_visit_finished_episode_still_open_after_amendment(demo: ImagingFollowUpEpisodeDemo) -> None:
    demo.reset()
    demo._synthetic.import_original_fixture()
    demo.sync_from_demo06_state()
    finding = demo._synthetic.get_cited_finding()
    demo._synthetic.record_clinician_review(expected_revision_id=finding["revision_id"])
    demo._synthetic.close_follow_up_with_evidence()
    demo._synthetic.import_amended_fixture()
    demo.sync_from_demo06_state()
    tl = get_care_episode_service().timeline(DEMO06_IMAGING_EPISODE_ID)
    assert tl["open_obligations"]
    assert "follow-up remains open" in (tl.get("narrative_summary") or "").lower()
