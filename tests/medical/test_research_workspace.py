"""MEDX research workspace — reproducible synthetic study runs and failure modes."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.pet.principal import MedxPrincipal
from src.medical.research.authz import ResearchAuthorizationError
from src.medical.research.constants import (
    ANALYSIS_CODE_COMPLETENESS,
    ANALYSIS_CODE_FORECAST_PERF,
    DEFAULT_RESEARCH_POLICY,
    DEMO_TENANT_ID,
)
from src.medical.research.db import migrate_research_schema, reset_research_connection_cache
from src.medical.research.fixtures import seed_research_demo
from src.medical.research.models import StudyRunState, ValidationFailureCode
from src.medical.research.repository import ResearchRepository
from src.medical.access_lifecycle.service import reset_medx_access_lifecycle_service
from src.medical.research.service import MedxResearchWorkspaceService, reset_medx_research_service_cache


@pytest.fixture
def research_stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "research.sqlite3"
    monkeypatch.setenv("MEDX_RESEARCH_DB_PATH", str(db))
    reset_research_connection_cache()
    reset_medx_research_service_cache()
    reset_medx_access_lifecycle_service()
    repo = ResearchRepository()
    meta = seed_research_demo(repo, tenant_id=DEMO_TENANT_ID)
    principal = MedxPrincipal(
        tenant_id=DEMO_TENANT_ID,
        actor_id="researcher-1",
        allowed_patient_ids=frozenset({"*"}),
        role="researcher",
    )
    reviewer = MedxPrincipal(
        tenant_id=DEMO_TENANT_ID,
        actor_id="reviewer-1",
        allowed_patient_ids=frozenset({"*"}),
        role="auditor",
    )
    svc = MedxResearchWorkspaceService(repo)
    yield svc, principal, reviewer, meta
    reset_medx_research_service_cache()
    reset_research_connection_cache()


def test_schema_migrates(research_stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "other.sqlite3"
    monkeypatch.setenv("MEDX_RESEARCH_DB_PATH", str(db))
    reset_research_connection_cache()
    from src.medical.research.db import get_research_connection

    migrate_research_schema(get_research_connection())
    tables = {
        r[0]
        for r in get_research_connection().execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ).fetchall()
    }
    assert "medx_research_study_run" in tables


def test_complete_reproducible_completeness_run(research_stack) -> None:
    svc, principal, reviewer, meta = research_stack
    begun = svc.begin_run(principal, study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"])
    run_id = begun["run"]["run_id"]
    executed = svc.execute_run(principal, run_id=run_id)
    assert executed["executed"] is True
    reviewed = svc.review_run(reviewer, run_id=run_id)
    assert reviewed["run"]["state"] == StudyRunState.REVIEWED.value
    assert reviewed["run"]["manifest"]["reviewed_by"] == reviewer.actor_id

    repro = svc.reproduce_run(principal, run_id=run_id)
    assert repro["reproduced"] is True
    assert repro["numerical_output"]["observed_total"] == reviewed["run"]["numerical_output"]["observed_total"]


def test_expired_study_approval(research_stack) -> None:
    svc, principal, _, _ = research_stack
    with pytest.raises(ResearchAuthorizationError):
        svc.begin_run(principal, study_approval_id="approval-expired-demo")


def test_unavailable_input_version(research_stack) -> None:
    svc, principal, _, meta = research_stack
    with pytest.raises(ResearchAuthorizationError) as exc:
        svc.begin_run(
            principal,
            study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"],
            site_versions={"site-alpha": "v99", "site-beta": "v1", "site-gamma": "v1"},
        )
    assert ValidationFailureCode.INPUT_VERSION_UNAVAILABLE.value in str(exc.value)


def test_changed_policy_suppresses_calibration(research_stack) -> None:
    svc, principal, _, _ = research_stack
    begun = svc.begin_run(principal, study_approval_id="approval-forecast-restricted-policy")
    run_id = begun["run"]["run_id"]
    out = svc.execute_run(principal, run_id=run_id)
    assert out["executed"] is True
    suppressed = [m for m in out["run"]["metrics"] if m.get("policy_suppressed")]
    assert suppressed


def test_policy_mismatch_fails_execute(research_stack) -> None:
    svc, principal, _, meta = research_stack
    begun = svc.begin_run(
        principal,
        study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"],
        policy_version="medx.research_policy.v2",
    )
    run_id = begun["run"]["run_id"]
    result = svc.execute_run(principal, run_id=run_id)
    assert result["executed"] is False
    codes = {e["code"] for e in result["run"]["validation_errors"]}
    assert ValidationFailureCode.POLICY_MISMATCH.value in codes


def test_wrong_code_version_fails_execution(research_stack) -> None:
    svc, principal, _, meta = research_stack
    begun = svc.begin_run(
        principal,
        study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"],
        analysis_code_version="medx.research.workflow.cohort_completeness.v999",
    )
    run_id = begun["run"]["run_id"]
    result = svc.execute_run(principal, run_id=run_id)
    assert result["executed"] is False
    codes = {e["code"] for e in result["run"]["validation_errors"]}
    assert ValidationFailureCode.CODE_VERSION_MISMATCH.value in codes


def test_corrected_site_aggregate_supersedes_prior(research_stack) -> None:
    svc, principal, reviewer, meta = research_stack
    begun = svc.begin_run(principal, study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"])
    run_id = begun["run"]["run_id"]
    svc.execute_run(principal, run_id=run_id)
    svc.review_run(reviewer, run_id=run_id)
    prior_observed = svc.repository.get_run(run_id).numerical_output["observed_total"]

    follow = svc.supersede_after_site_correction(principal, prior_run_id=run_id)
    new_run = follow["new_run"]
    assert follow["prior_state"] == StudyRunState.SUPERSEDED.value
    assert new_run["manifest"]["prior_run_id"] == run_id
    assert new_run["numerical_output"]["observed_total"] > prior_observed
    assert follow["input_change_summary"][0]["to_version"] == "v1-corrected-alpha"


def test_restart_after_interruption(research_stack) -> None:
    svc, principal, reviewer, meta = research_stack
    begun = svc.begin_run(
        principal,
        study_approval_id=meta["active_approvals"]["aggregate_forecast_performance_evaluation"],
    )
    run_id = begun["run"]["run_id"]
    interrupted = svc.execute_run(principal, run_id=run_id, simulate_interrupt_before_finalize=True)
    assert interrupted["interrupted"] is True
    token = interrupted["resume_token"]

    blocked = svc.execute_run(principal, run_id=run_id)
    assert blocked.get("resumable") is True

    resumed = svc.execute_run(principal, run_id=run_id, resume_token=token)
    assert resumed["executed"] is True
    svc.review_run(reviewer, run_id=run_id)


def test_restricted_export(research_stack) -> None:
    svc, principal, reviewer, _ = research_stack
    begun = svc.begin_run(principal, study_approval_id="approval-export-restricted")
    run_id = begun["run"]["run_id"]
    svc.execute_run(principal, run_id=run_id)
    svc.review_run(reviewer, run_id=run_id)
    with pytest.raises(ResearchAuthorizationError):
        svc.export_run(principal, run_id=run_id)


def test_compare_shows_completeness_before_headline(research_stack) -> None:
    svc, principal, reviewer, meta = research_stack
    left = svc.begin_run(principal, study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"])
    left_id = left["run"]["run_id"]
    svc.execute_run(principal, run_id=left_id)
    svc.review_run(reviewer, run_id=left_id)

    right = svc.supersede_after_site_correction(principal, prior_run_id=left_id)
    right_id = right["new_run"]["run_id"]

    cmp = svc.compare_runs(principal, left_run_id=left_id, right_run_id=right_id)
    incomplete_rows = [d for d in cmp["metric_deltas"] if d.get("completeness_before_headline")]
    assert incomplete_rows
    headline = next(d for d in cmp["metric_deltas"] if d["metric_id"] == "cohort_outcome_completeness_rate")
    assert headline["left_denominator"] == headline["right_denominator"]


def test_forecast_performance_workflow_constants(research_stack) -> None:
    svc, principal, reviewer, meta = research_stack
    begun = svc.begin_run(
        principal,
        study_approval_id=meta["active_approvals"]["aggregate_forecast_performance_evaluation"],
    )
    run_id = begun["run"]["run_id"]
    svc.execute_run(principal, run_id=run_id)
    svc.review_run(reviewer, run_id=run_id)
    record = svc.repository.get_run(run_id)
    assert record.manifest.analysis_code_version == ANALYSIS_CODE_FORECAST_PERF
    assert record.manifest.study_purpose.value == "aggregate_forecast_performance_evaluation"


def test_withdraw_run(research_stack) -> None:
    svc, principal, _, meta = research_stack
    begun = svc.begin_run(principal, study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"])
    run_id = begun["run"]["run_id"]
    withdrawn = svc.withdraw_run(principal, run_id=run_id)
    assert withdrawn["run"]["state"] == StudyRunState.WITHDRAWN.value


def test_authorized_export(research_stack) -> None:
    svc, principal, reviewer, meta = research_stack
    begun = svc.begin_run(principal, study_approval_id=meta["active_approvals"]["cohort_completeness_assessment"])
    run_id = begun["run"]["run_id"]
    svc.execute_run(principal, run_id=run_id)
    svc.review_run(reviewer, run_id=run_id)
    export = svc.export_run(principal, run_id=run_id)
    assert export["non_identifying"] is True
    assert export["provenance"]["policy_version"] == DEFAULT_RESEARCH_POLICY
