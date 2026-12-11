"""MEDX silent pilot protocol, adjudication, and shadow evaluator (synthetic only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.silent_pilot.adjudication import build_reference_decision, reviewers_disagree
from src.medical.silent_pilot.evidence_view import artifacts_visible_at_cutoff, filter_frozen_view
from src.medical.silent_pilot.models import FollowUpExpectation, ReviewerAssessment
from src.medical.silent_pilot.protocol import load_protocol
from src.medical.silent_pilot.runner import SilentPilotRunner, run_silent_pilot_eval
from src.medical.silent_pilot.shadow_evaluator import MedxShadowEvaluator
from src.medical.silent_pilot.synthetic_cases import build_all_eval_cases, case_by_id
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

HEADERS = {
    FIXTURE_ACTOR_HEADER: "demo-clinician",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


def test_protocol_pending_thresholds_and_agenda() -> None:
    protocol = load_protocol()
    assert protocol["workflow_first"] == "imaging_follow_up"
    assert protocol["acceptance_thresholds"]["status"] == "pending_hospital_approval"
    agenda = protocol.get("agenda_awaiting_hospital_owner") or []
    assert len(agenda) >= 5


def test_reviewers_disagree_requires_adjudication() -> None:
    assessments = [
        ReviewerAssessment("a", ["x"], FollowUpExpectation.EXPECTED, ["e1"]),
        ReviewerAssessment("b", ["x"], FollowUpExpectation.NOT_EXPECTED, ["e2"]),
    ]
    assert reviewers_disagree(assessments)
    with pytest.raises(ValueError, match="adjudication required"):
        build_reference_decision(
            case_id="c",
            checkpoint_id="cp",
            sealed_at="t",
            assessments=assessments,
        )


def test_late_amendment_excluded_from_frozen_view() -> None:
    case = case_by_id("syn-imaging-late-amendment")
    assert case is not None
    view = filter_frozen_view(case.frozen)
    kinds = {a.kind for a in view.artifacts}
    assert "imaging_report_amended" not in kinds
    assert len(artifacts_visible_at_cutoff(case.frozen.artifacts, evidence_cutoff_at=case.frozen.evidence_cutoff_at)) == 1


def test_conflicting_reviewers_adjudication_sealed() -> None:
    case = case_by_id("syn-imaging-conflicting-reviewers")
    assert case is not None
    assert case.reference.adjudication is not None
    assert case.reference.follow_up_expected == FollowUpExpectation.EXPECTED
    assert len(case.reference.content_hash) == 64


def test_corrected_adjudication_new_revision() -> None:
    case = case_by_id("syn-imaging-corrected-adjudication")
    assert case is not None
    assert case.reference.revision == 2
    assert case.reference.supersedes_revision == 1
    assert case.reference.correction_reason


def test_shadow_evaluator_scenarios() -> None:
    evaluator = MedxShadowEvaluator()
    by_id = {c.case_id: c for c in build_all_eval_cases()}

    conflict = evaluator.compare(
        by_id["syn-imaging-conflicting-reviewers"].frozen,
        reference=by_id["syn-imaging-conflicting-reviewers"].reference,
        shadow_spec=by_id["syn-imaging-conflicting-reviewers"].shadow_spec,
    )
    assert conflict.follow_up_match_shadow is False

    amend = evaluator.compare(
        by_id["syn-imaging-late-amendment"].frozen,
        reference=by_id["syn-imaging-late-amendment"].reference,
        shadow_spec=by_id["syn-imaging-late-amendment"].shadow_spec,
    )
    assert amend.baseline.amendment_timing_ok is True
    assert amend.shadow.amendment_timing_ok is True
    assert amend.baseline.follow_up_expected == FollowUpExpectation.EXPECTED

    cite = evaluator.compare(
        by_id["syn-imaging-incorrect-citation"].frozen,
        reference=by_id["syn-imaging-incorrect-citation"].reference,
        shadow_spec=by_id["syn-imaging-incorrect-citation"].shadow_spec,
    )
    assert cite.citation_valid_shadow == 0
    assert cite.citation_total_shadow == 1

    grant = evaluator.compare(
        by_id["syn-imaging-grant-revoked"].frozen,
        reference=by_id["syn-imaging-grant-revoked"].reference,
        shadow_spec=by_id["syn-imaging-grant-revoked"].shadow_spec,
    )
    assert grant.baseline.abstained is True
    assert grant.shadow.abstained is True

    incomplete = evaluator.compare(
        by_id["syn-imaging-incomplete-followup"].frozen,
        reference=by_id["syn-imaging-incomplete-followup"].reference,
        shadow_spec=by_id["syn-imaging-incomplete-followup"].shadow_spec,
    )
    assert incomplete.unresolved_at_checkpoint is True


def test_reproducible_report_structure(tmp_path: Path) -> None:
    report = run_silent_pilot_eval(repo_root=Path(__file__).resolve().parents[2])
    assert report["synthetic_label"] == "SYNTHETIC_MEDX_ENGINEERING_EVIDENCE"
    assert report["live_clinician_patient_task_surfaces"] is False
    assert report["cases_total"] == 7
    metrics = report["metrics"]["measurements"]
    assert metrics["expected_follow_up_capture_shadow"]["denominator"] == 7
    assert report["metrics"]["threshold_evaluation"]["status"] == "not_applied_pending_hospital_approval"

    out = tmp_path / "report.json"
    out.write_text(json.dumps(report, sort_keys=True), encoding="utf-8")
    again = json.loads(out.read_text(encoding="utf-8"))
    assert again["cases_total"] == 7


def test_silent_pilot_api_engineering_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    client = TestClient(app)
    agenda = client.get("/api/medx/workflow/pilot/silent-eval/protocol-agenda", headers=HEADERS)
    assert agenda.status_code == 200
    assert agenda.json()["synthetic_label"] == "SYNTHETIC_MEDX_ENGINEERING_EVIDENCE"

    run = client.post("/api/medx/workflow/pilot/silent-eval/run", headers=HEADERS)
    assert run.status_code == 200
    body = run.json()
    assert body["live_clinician_patient_task_surfaces"] is False
    assert "SYNTHETIC_MEDX_ENGINEERING" in body["deployment_note"]


def test_runner_covers_all_fixture_ids() -> None:
    fixture = json.loads(
        (Path(__file__).resolve().parents[2] / "fixtures/medical/silent_pilot/cases_v1.json").read_text(
            encoding="utf-8"
        )
    )
    fixture_ids = {c["case_id"] for c in fixture["cases"]}
    built_ids = {c.case_id for c in build_all_eval_cases()}
    assert fixture_ids == built_ids
