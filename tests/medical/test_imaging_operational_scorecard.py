"""MEDX synthetic imaging operational scorecard — care-team metrics, simulation, and verification."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.medical.imaging_operational.authz import OperationalScopeError, filter_episodes_for_principal
from src.medical.imaging_operational.episode_store import ImagingOperationalStore
from src.medical.imaging_operational.metrics import compute_all_metrics
from src.medical.imaging_operational.policy import OperationalScorecardPolicy, load_operational_scorecard_policy
from src.medical.imaging_operational.recorded_bundle import load_recorded_episodes_fixture
from src.medical.imaging_operational.scorecard import ImagingOperationalScorecardService
from src.medical.imaging_operational.simulation import SIMULATION_LABEL, run_coverage_simulation
from src.medical.imaging_operational.verification import verify_scorecard_against_transitions
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal
from src.medical.imaging_operational.service_factory import (
    get_imaging_operational_scorecard_service,
    get_imaging_operational_store,
)


@pytest.fixture
def operational_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "operational.sqlite3"
    monkeypatch.setenv("S3M_MEDX_OPERATIONAL_SCORECARD_DB", str(db))
    get_imaging_operational_store.cache_clear()
    get_imaging_operational_scorecard_service.cache_clear()
    return db


def _lead_principal():
    p = resolve_fixture_principal("care-team-imaging-lead", MEDX_FIXTURE_DEMO_TOKEN)
    assert p is not None
    return p


def _radiologist_principal():
    p = resolve_fixture_principal("care-team-radiologist", MEDX_FIXTURE_DEMO_TOKEN)
    assert p is not None
    return p


def test_recorded_fixture_provenance_prompts_52_55() -> None:
    payload = json.loads(
        Path("fixtures/medical/imaging_operational/recorded_episodes_prompt_52_55_v1.json").read_text(
            encoding="utf-8"
        )
    )
    sources = payload["prompt_sources"]
    assert sources["52"] == "episode_milestones"
    assert sources["55"] == "verified_closure_evidence"
    episodes = load_recorded_episodes_fixture()
    assert len(episodes) >= 7
    sample = next(e for e in episodes if e.episode_id == "img-op-ep-001")
    assert sample.referrals and sample.closure_evidence and sample.patient_exchanges


def test_metrics_definitions_include_policy_fields(operational_db: Path) -> None:
    policy = load_operational_scorecard_policy()
    episodes = load_recorded_episodes_fixture()
    scoped = [e for e in episodes if e.care_team_id == "imaging-followup-alpha"]
    metrics = compute_all_metrics(scoped, policy=policy, snapshot_at="2026-07-15T12:00:00Z")
    assert len(metrics) == 7
    for m in metrics:
        assert m.definition.policy_version == policy.policy_version
        assert m.definition.time_window_days == policy.time_window_days
        assert m.definition.formula


def test_workflow_time_distinct_from_intake_and_recovery(operational_db: Path) -> None:
    episodes = load_recorded_episodes_fixture()
    metrics = compute_all_metrics(
        episodes, policy=load_operational_scorecard_policy(), snapshot_at="2026-07-15T12:00:00Z"
    )
    wf = metrics[0].workflow_time_totals
    assert wf["wait_source_intake_ms"] > 0
    assert wf["wait_system_recovery_ms"] > 0
    assert wf["elapsed_workflow_ms"] > 0


def test_overdue_and_reopen_metrics(operational_db: Path) -> None:
    policy = load_operational_scorecard_policy()
    episodes = [e for e in load_recorded_episodes_fixture() if e.care_team_id == "imaging-followup-alpha"]
    metrics = {m.metric_id: m for m in compute_all_metrics(episodes, policy=policy, snapshot_at="2026-07-15T12:00:00Z")}
    assert metrics["overdue_follow_up"].numerator >= 1
    assert metrics["reopen_frequency"].numerator >= 1
    assert metrics["duplicate_obligations"].numerator >= 1


def test_scorecard_verification_matches_transitions(operational_db: Path) -> None:
    store = ImagingOperationalStore(operational_db)
    svc = ImagingOperationalScorecardService(store)
    principal = _lead_principal()
    body = svc.build_team_scorecard(principal)
    assert body["verification"]["verified"] is True
    assert body["metric_family"] == "care_team_operational"
    assert "research_cohort_aggregate" in body["excluded_families"]


def test_incomplete_coverage_visible(operational_db: Path) -> None:
    svc = ImagingOperationalScorecardService(ImagingOperationalStore(operational_db))
    body = svc.build_team_scorecard(_lead_principal())
    assert body["coverage"]["incomplete_data_visible"] is True
    assert "missing_ack_milestone" in body["coverage"]["episode_coverage_gaps"]


def test_restricted_scope_excludes_other_team(operational_db: Path) -> None:
    episodes = load_recorded_episodes_fixture()
    principal = _radiologist_principal()
    scoped = filter_episodes_for_principal(episodes, principal)
    assert all(e.care_team_id == "imaging-followup-alpha" for e in scoped)
    assert not any(e.episode_id == "img-op-ep-beta-scope" for e in scoped)


def test_drill_down_requires_patient_grant(operational_db: Path) -> None:
    store = ImagingOperationalStore(operational_db)
    store.upsert_episodes(load_recorded_episodes_fixture())
    svc = ImagingOperationalScorecardService(store)
    narrow = resolve_fixture_principal("demo-import", MEDX_FIXTURE_DEMO_TOKEN)
    assert narrow is not None
    assert svc.episode_detail(narrow, "img-op-ep-001") is None
    assert svc.episode_detail(_radiologist_principal(), "img-op-ep-001") is not None


def test_preserve_scorecard_on_recalculation(operational_db: Path) -> None:
    store = ImagingOperationalStore(operational_db)
    svc = ImagingOperationalScorecardService(store)
    first = svc.build_team_scorecard(_lead_principal())
    second = svc.build_team_scorecard(_lead_principal(), supersede_run_id=first["run_id"])
    history = svc.list_scorecard_history(_lead_principal())
    assert len(history) >= 2
    old = next(h for h in history if h["run_id"] == first["run_id"])
    assert old.get("superseded_by") == second["run_id"]


def test_late_event_and_transfer_timing(operational_db: Path) -> None:
    episodes = load_recorded_episodes_fixture()
    ep = next(e for e in episodes if e.episode_id == "img-op-ep-001")
    late = next(m for m in ep.milestones if m.kind == "imaging_report_finalized")
    assert late.recorded_at > late.occurred_at
    transfer = ep.referrals[0]
    assert transfer.accepted_at
    minutes = (
        __import__("src.medical.imaging_operational.metrics", fromlist=["_minutes_between"])._minutes_between(
            transfer.proposed_at, transfer.accepted_at
        )
    )
    assert minutes == 180.0


def test_simulation_labeled_and_reports_workload_shift(operational_db: Path) -> None:
    policy = load_operational_scorecard_policy()
    episodes = [e for e in load_recorded_episodes_fixture() if e.care_team_id == "imaging-followup-alpha"]
    result = run_coverage_simulation(episodes, policy=policy, snapshot_at="2026-07-15T12:00:00Z")
    assert result["simulation_label"] == SIMULATION_LABEL
    assert result["unresolved_work"]["stressed_unassigned"] >= result["unresolved_work"]["baseline_unassigned"]


def test_policy_change_alters_time_window(monkeypatch: pytest.MonkeyPatch, operational_db: Path) -> None:
    policy = load_operational_scorecard_policy()
    alt = OperationalScorecardPolicy(
        policy_version="alt_policy",
        service_line_id=policy.service_line_id,
        metric_family=policy.metric_family,
        excluded_families=policy.excluded_families,
        time_window_days=30,
        suppression_threshold=policy.suppression_threshold,
        paused_exclude_numerator=policy.paused_exclude_numerator,
        paused_count_denominator=policy.paused_count_denominator,
        missing_exclude_numerator=policy.missing_exclude_numerator,
        missing_include_denominator=policy.missing_include_denominator,
        raw_metrics=policy.raw_metrics,
    )
    store = ImagingOperationalStore(operational_db)
    svc = ImagingOperationalScorecardService(store, policy=alt)
    body = svc.build_team_scorecard(_lead_principal())
    assert body["time_window_days"] == 30
    assert body["policy_version"] == "alt_policy"


def test_reopened_case_included_in_metrics(operational_db: Path) -> None:
    episodes = load_recorded_episodes_fixture()
    policy = load_operational_scorecard_policy()
    metrics = compute_all_metrics(
        [e for e in episodes if e.care_team_id == "imaging-followup-alpha"],
        policy=policy,
        snapshot_at="2026-07-15T12:00:00Z",
    )
    reopen = next(m for m in metrics if m.metric_id == "reopen_frequency")
    assert reopen.numerator >= 1


def test_repeat_calculation_after_corrected_event(operational_db: Path) -> None:
    store = ImagingOperationalStore(operational_db)
    episodes = load_recorded_episodes_fixture()
    store.upsert_episodes(episodes)
    svc = ImagingOperationalScorecardService(store)
    first = svc.build_team_scorecard(_lead_principal())
    corrected = deepcopy(next(e for e in episodes if e.episode_id == "img-op-ep-003-overdue"))
    corrected.status = "closed"
    store.upsert_episodes([corrected])
    second = svc.build_team_scorecard(_lead_principal(), supersede_run_id=first["run_id"])
    overdue_first = next(m for m in first["metrics"] if m["metric_id"] == "overdue_follow_up")
    overdue_second = next(m for m in second["metrics"] if m["metric_id"] == "overdue_follow_up")
    assert overdue_second["numerator"] <= overdue_first["numerator"]


def test_suppression_for_beyond_team_breakdown(operational_db: Path) -> None:
    from src.medical.imaging_operational.metrics import apply_metric_suppression

    policy = load_operational_scorecard_policy()
    episodes = load_recorded_episodes_fixture()
    metrics = compute_all_metrics(
        episodes, policy=policy, snapshot_at="2026-07-15T12:00:00Z"
    )
    rows, keys = apply_metric_suppression(
        metrics, threshold=policy.suppression_threshold, beyond_team_breakdown=True
    )
    assert isinstance(rows, list)


def test_out_of_scope_team_raises(operational_db: Path) -> None:
    episodes = load_recorded_episodes_fixture()
    with pytest.raises(OperationalScopeError):
        filter_episodes_for_principal(episodes, _radiologist_principal(), requested_team_id="imaging-followup-beta")


def test_verification_detects_tampered_scorecard(operational_db: Path) -> None:
    policy = load_operational_scorecard_policy()
    episodes = [e for e in load_recorded_episodes_fixture() if e.care_team_id == "imaging-followup-alpha"]
    scorecard = {"metrics": [{"metric_id": "overdue_follow_up", "numerator": 999, "denominator": 1}]}
    verify = verify_scorecard_against_transitions(
        scorecard, episodes, policy=policy, snapshot_at="2026-07-15T12:00:00Z"
    )
    assert verify["verified"] is False
    assert verify["mismatches"]
