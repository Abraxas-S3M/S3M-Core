"""MEDX research cohort definition, approval, and local execution — synthetic sites only."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.cohort.constants import SYNTHETIC_PROFILE_SITE_ALPHA, SYNTHETIC_PROFILE_SITE_BETA
from src.medical.cohort.errors import (
    MedxCohortForbiddenError,
    MedxCohortProfileError,
    MedxCohortStateError,
    MedxCohortValidationError,
)
from src.medical.cohort.fixtures import DEFAULT_COMPATIBLE_PROFILE, minimal_t2d_cohort_body
from src.medical.cohort.models import ApprovalStatus, TimeWindowSpec
from src.medical.cohort.principal import MedxResearchPrincipal, ResearchDataPermission
from src.medical.cohort.service import MedxCohortService
from src.medical.cohort.store import CohortStore
from src.medical.cohort.synthetic_datasets import site_alpha_snapshot, site_beta_snapshot


STUDY_PURPOSE = "Type 2 diabetes outcomes surveillance (synthetic)"


@pytest.fixture
def cohort_stack(tmp_path: Path) -> tuple[MedxCohortService, MedxResearchPrincipal, MedxResearchPrincipal, MedxResearchPrincipal]:
    store = CohortStore(tmp_path / "cohort.db")
    svc = MedxCohortService(store)
    author = MedxResearchPrincipal.researcher_draft(study_purpose=STUDY_PURPOSE)
    reviewer = MedxResearchPrincipal.reviewer(study_purpose=STUDY_PURPOSE)
    executor = MedxResearchPrincipal.executor(study_purpose=STUDY_PURPOSE)
    return svc, author, reviewer, executor


def _approve_minimal_definition(svc: MedxCohortService, author, reviewer) -> tuple[str, int]:
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    created = svc.create_definition_draft(
        author,
        body=body,
        compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE,
    )
    did = created["definition"]["definition_id"]
    version = created["definition"]["version"]
    svc.submit_for_review(author, definition_id=did, version=version)
    svc.approve_definition(reviewer, definition_id=did, version=version)
    return did, version


def test_unauthorized_study_creation_wrong_purpose(cohort_stack) -> None:
    svc, author, _, _ = cohort_stack
    body = minimal_t2d_cohort_body(study_purpose="Different purpose")
    with pytest.raises(MedxCohortForbiddenError):
        svc.create_definition_draft(author, body=body, compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE)


def test_unapproved_execution_rejected(cohort_stack) -> None:
    svc, author, _, executor = cohort_stack
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    created = svc.create_definition_draft(
        author,
        body=body,
        compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE,
    )
    did = created["definition"]["definition_id"]
    version = created["definition"]["version"]
    snap = site_alpha_snapshot()
    with pytest.raises(MedxCohortStateError):
        svc.execute_run(
            executor,
            definition_id=did,
            version=version,
            site_id=snap.site_id,
            data_checkpoint_id=snap.data_checkpoint_id,
            trial_mode=True,
        )


def test_unsupported_query_definition_rejects_sql(cohort_stack) -> None:
    svc, _, _, _ = cohort_stack
    with pytest.raises(MedxCohortValidationError):
        svc.validate_unsupported_query(
            {
                "dialect": "medx_cohort_dsl_v1",
                "aggregate_measures": ["count_eligible"],
                "root": {"type": "field_eq", "field": "age_years", "value": 1},
                "raw_sql": "SELECT * FROM patients",
            }
        )
    with pytest.raises(MedxCohortValidationError):
        svc.validate_unsupported_query(
            {
                "dialect": "wrong_dialect",
                "aggregate_measures": ["count_eligible"],
                "root": {"type": "age_gte", "years": 18},
            }
        )


def test_unbounded_window_rejected(cohort_stack) -> None:
    svc, author, _, _ = cohort_stack
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    body = body.__class__(
        **{
            **body.__dict__,
            "time_window": TimeWindowSpec(start_offset_days=0, end_offset_days=99999),
        }
    )
    with pytest.raises(MedxCohortValidationError):
        svc.create_definition_draft(author, body=body, compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE)


def test_late_correction_requires_new_version(cohort_stack) -> None:
    svc, author, reviewer, executor = cohort_stack
    did, v1 = _approve_minimal_definition(svc, author, reviewer)
    snap = site_alpha_snapshot()
    run1 = svc.execute_run(
        executor,
        definition_id=did,
        version=v1,
        site_id=snap.site_id,
        data_checkpoint_id=snap.data_checkpoint_id,
        trial_mode=True,
    )
    body_v2 = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    body_v2 = body_v2.__class__(
        **{
            **body_v2.__dict__,
            "time_window": TimeWindowSpec(start_offset_days=0, end_offset_days=180),
        }
    )
    svc.supersede_with_new_version(
        author,
        definition_id=did,
        old_version=v1,
        new_body=body_v2,
        compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE,
    )
    versions = svc.list_definition_versions(did)
    assert any(v["approval_status"] == ApprovalStatus.SUPERSEDED.value for v in versions)
    assert any(v["approval_status"] == ApprovalStatus.PENDING_REVIEW.value for v in versions)
    v2 = max(v["version"] for v in versions)
    svc.approve_definition(reviewer, definition_id=did, version=v2)
    run2 = svc.execute_run(
        executor,
        definition_id=did,
        version=v2,
        site_id=snap.site_id,
        data_checkpoint_id=snap.data_checkpoint_id,
        trial_mode=True,
    )
    assert run1["definition_version"] != run2["definition_version"]


def test_temporal_cutoff_excludes_cases(cohort_stack) -> None:
    svc, author, reviewer, executor = cohort_stack
    did, version = _approve_minimal_definition(svc, author, reviewer)
    snap = site_alpha_snapshot()
    full = svc.execute_run(
        executor,
        definition_id=did,
        version=version,
        site_id=snap.site_id,
        data_checkpoint_id=snap.data_checkpoint_id,
        trial_mode=True,
    )
    cut = svc.execute_run(
        executor,
        definition_id=did,
        version=version,
        site_id=snap.site_id,
        data_checkpoint_id=snap.data_checkpoint_id,
        trial_mode=True,
        temporal_cutoff_days=30,
    )
    assert cut["result"]["denominator_eligible"] <= full["result"]["denominator_eligible"]


def test_compiler_determinism(cohort_stack) -> None:
    svc, author, reviewer, _ = cohort_stack
    _approve_minimal_definition(svc, author, reviewer)
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    snap = site_alpha_snapshot()
    report = svc.compiler_determinism_check(
        body=body,
        site_id=snap.site_id,
        compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE,
        data_checkpoint_id=snap.data_checkpoint_id,
    )
    assert report["digest_stable"] is True
    assert report["fingerprint_stable"] is True
    assert report["aggregates_stable"] is True


def test_incompatible_data_profile(cohort_stack) -> None:
    svc, author, reviewer, executor = cohort_stack
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    created = svc.create_definition_draft(
        author,
        body=body,
        compatible_data_profile_version=SYNTHETIC_PROFILE_SITE_BETA,
    )
    did = created["definition"]["definition_id"]
    version = created["definition"]["version"]
    svc.submit_for_review(author, definition_id=did, version=version)
    svc.approve_definition(reviewer, definition_id=did, version=version)
    snap = site_alpha_snapshot()
    with pytest.raises(MedxCohortProfileError):
        svc.execute_run(
            executor,
            definition_id=did,
            version=version,
            site_id=snap.site_id,
            data_checkpoint_id=snap.data_checkpoint_id,
            trial_mode=True,
        )


def _approve_for_profile(
    svc: MedxCohortService, author, reviewer, profile: str
) -> tuple[str, int]:
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    created = svc.create_definition_draft(
        author,
        body=body,
        compatible_data_profile_version=profile,
    )
    did = created["definition"]["definition_id"]
    version = created["definition"]["version"]
    svc.submit_for_review(author, definition_id=did, version=version)
    svc.approve_definition(reviewer, definition_id=did, version=version)
    return did, version


def test_rerun_after_definition_change_not_comparable_without_review(cohort_stack) -> None:
    svc, author, reviewer, executor = cohort_stack
    did_a, v_a = _approve_for_profile(svc, author, reviewer, SYNTHETIC_PROFILE_SITE_ALPHA)
    did_b, v_b = _approve_for_profile(svc, author, reviewer, SYNTHETIC_PROFILE_SITE_BETA)
    alpha = site_alpha_snapshot()
    beta = site_beta_snapshot()
    r_alpha = svc.execute_run(
        executor,
        definition_id=did_a,
        version=v_a,
        site_id=alpha.site_id,
        data_checkpoint_id=alpha.data_checkpoint_id,
        trial_mode=True,
    )
    r_beta = svc.execute_run(
        executor,
        definition_id=did_b,
        version=v_b,
        site_id=beta.site_id,
        data_checkpoint_id=beta.data_checkpoint_id,
        trial_mode=True,
    )
    comp = svc.check_cross_site_comparability()
    assert comp["poolable"] is False
    assert "index_event_mapping_mismatch" in comp["warnings"]
    assert r_alpha["result"]["denominator_eligible"] != r_beta["result"]["denominator_eligible"]


def test_cohort_run_denominator_and_incomplete_follow_up(cohort_stack) -> None:
    svc, author, reviewer, executor = cohort_stack
    did, version = _approve_minimal_definition(svc, author, reviewer)
    snap = site_alpha_snapshot()
    run = svc.execute_run(
        executor,
        definition_id=did,
        version=version,
        site_id=snap.site_id,
        data_checkpoint_id=snap.data_checkpoint_id,
        trial_mode=True,
    )
    result = run["result"]
    assert result["denominator_eligible"] >= 1
    assert result["incomplete_follow_up_count"] >= 1
    assert result["denominator_eligible"] == result["aggregates"].get("count_eligible") or result["aggregates"].get(
        "count_eligible"
    ) == "suppressed"
    incomplete_cases = [
        c for c in result["trial_inspection"] if c["eligibility"] == "eligible_incomplete_follow_up"
    ]
    assert len(incomplete_cases) == result["incomplete_follow_up_count"]


def test_approval_retirement_supersession_retains_history(cohort_stack) -> None:
    svc, author, reviewer, _ = cohort_stack
    did, v1 = _approve_minimal_definition(svc, author, reviewer)
    svc.retire_definition(reviewer, definition_id=did, version=v1)
    versions = svc.list_definition_versions(did)
    assert len(versions) == 1
    assert versions[0]["approval_status"] == ApprovalStatus.RETIRED.value
    rec = svc._store.get_definition(did, v1)
    assert rec is not None


def test_executor_cannot_create_draft(cohort_stack) -> None:
    svc, _, _, executor = cohort_stack
    body = minimal_t2d_cohort_body(study_purpose=STUDY_PURPOSE)
    with pytest.raises(MedxCohortForbiddenError):
        svc.create_definition_draft(executor, body=body, compatible_data_profile_version=DEFAULT_COMPATIBLE_PROFILE)


def test_research_permissions_distinct_from_care_role() -> None:
    """Research principal carries study identity; no patient-care wildcard scope."""
    author = MedxResearchPrincipal.researcher_draft()
    assert author.role == "researcher"
    assert ResearchDataPermission.DEFINE_DRAFT in author.permissions
    assert not author.has_permission(ResearchDataPermission.REVIEW_DEFINITION)


def test_trial_mode_redacted_without_inspect_on_non_trial(cohort_stack) -> None:
    svc, author, reviewer, executor = cohort_stack
    did, version = _approve_minimal_definition(svc, author, reviewer)
    snap = site_alpha_snapshot()
    run = svc.execute_run(
        executor,
        definition_id=did,
        version=version,
        site_id=snap.site_id,
        data_checkpoint_id=snap.data_checkpoint_id,
        trial_mode=False,
    )
    assert "trial_inspection" not in run["result"]
    assert run["result"].get("trial_inspection_redacted") is True
