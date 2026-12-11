"""MEDX forecast ledger — provenance, outcomes, grants, and synthetic cohort metrics."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.forecast.constants import FIXED_HORIZON_DAYS, SYNTHETIC_FORECAST_TARGET
from src.medical.forecast.fixtures import (
    PATIENT_FORECAST_DEMO,
    TENANT_FORECAST_DEMO,
    intake_outcome_followup,
    seed_forecast_demo_patient,
)
from src.medical.forecast.models import ForecastRevisionCause, OutcomeLinkageState
from src.medical.forecast.policy import ForecastPolicy
from src.medical.forecast.service import MedxForecastService
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import PatientEvidenceStore


@pytest.fixture
def forecast_stack(tmp_path: Path) -> tuple[MedxForecastService, MedxPrincipal, dict]:
    store = PatientEvidenceStore(tmp_path / "pet.db")
    evidence = PatientEvidenceService(store)
    principal = MedxPrincipal(
        tenant_id=TENANT_FORECAST_DEMO,
        actor_id="clin-forecast",
        allowed_patient_ids=frozenset({PATIENT_FORECAST_DEMO, "*"}),
    )
    meta = seed_forecast_demo_patient(evidence, principal)
    svc = MedxForecastService(evidence)
    return svc, principal, meta


def test_schema_migration_v4_forecast_tables(tmp_path: Path) -> None:
    store = PatientEvidenceStore(tmp_path / "pet.db")
    row = store.connection.execute("SELECT version FROM schema_meta WHERE id=1;").fetchone()
    assert int(row["version"]) >= 5
    tables = {
        r[0]
        for r in store.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ).fetchall()
    }
    assert "medx_forecast_ledger" in tables
    assert "authorized_evidence_snapshots" in tables


def test_look_ahead_prevention_at_earlier_checkpoint(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp_early, cp_late = meta["checkpoints"][1], meta["checkpoints"][2]
    early = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp_early)
    late = svc.issue_forecast(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        evidence_checkpoint_commit_seq=cp_late,
        force_reissue=True,
    )
    assert early["forecast"]["score"] != late["forecast"]["score"]
    hist = svc.list_forecast_history(principal, patient_id=PATIENT_FORECAST_DEMO)
    assert len(hist["forecasts"]) == 2
    cmp_detail = svc.clinician_demo_comparison(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        forecast_ids=[early["forecast"]["forecast_id"], late["forecast"]["forecast_id"]],
    )
    assert cmp_detail["what_changed"]["revision_cause"] == ForecastRevisionCause.NEW_EVIDENCE.value
    early_inputs = cmp_detail["forecasts"][0]["inputs_at_checkpoint"]
    assert all(float(r["payload"]["quantity"]["value"]) <= 6.9 for r in early_inputs if r["payload"].get("loinc"))


def test_repeated_issuance_idempotent(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp = meta["checkpoints"][1]
    first = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    second = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    assert second.get("duplicate") is True
    assert second["forecast"]["forecast_id"] == first["forecast"]["forecast_id"]


def test_producer_version_change_same_checkpoint(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp = meta["checkpoints"][1]
    v1 = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    v2 = svc.issue_forecast(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        evidence_checkpoint_commit_seq=cp,
        producer_version="1.1.0",
        revision_cause=ForecastRevisionCause.PRODUCER_VERSION,
        force_reissue=True,
    )
    assert v1["forecast"]["forecast_id"] != v2["forecast"]["forecast_id"]
    assert v2["forecast"]["revision_cause"] == ForecastRevisionCause.PRODUCER_VERSION.value


def test_abstention_insufficient_coverage(tmp_path: Path) -> None:
    store = PatientEvidenceStore(tmp_path / "pet.db")
    evidence = PatientEvidenceService(store)
    principal = MedxPrincipal.demo(tenant_id="t-abstain", patient_id="p-abstain")
    store.ensure_patient(tenant_id="t-abstain", patient_id="p-abstain")
    svc = MedxForecastService(
        evidence,
        policy=ForecastPolicy(
            policy_version="test",
            allowed_targets={SYNTHETIC_FORECAST_TARGET},
            allowed_producer_ids={"medx.synthetic_deterministic_predictor"},
            min_observation_count=1,
            fixed_horizon_days=FIXED_HORIZON_DAYS,
            abstain_on_unresolved_chain=False,
        ),
    )
    # Global commit seq starts at 1 even without observations — no HbA1c rows at checkpoint 1.
    out = svc.issue_forecast(principal, patient_id="p-abstain", evidence_checkpoint_commit_seq=1, force_reissue=True)
    assert out["forecast"]["score"] is None
    assert out["forecast"]["abstention_reason"]


def test_missing_follow_up_stays_unresolved(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp = meta["checkpoints"][0]
    issued = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    fid = issued["forecast"]["forecast_id"]
    svc.link_outcome(
        principal,
        forecast_id=fid,
        linkage_state=OutcomeLinkageState.FOLLOW_UP_INCOMPLETE,
    )
    cohort = svc.cohort_evaluation(principal)
    assert cohort["calibration"]["eligible_observations"] == 0
    assert cohort["outcome_completeness"]["follow_up_incomplete"] >= 1


def test_outcome_observed_and_correction_preserves_history(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    evidence_svc = svc._evidence
    cp = meta["checkpoints"][1]
    issued = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    fid = issued["forecast"]["forecast_id"]
    first = svc.link_outcome(
        principal,
        forecast_id=fid,
        linkage_state=OutcomeLinkageState.OBSERVED,
        observed_hba1c=7.6,
        source_event_revision_id=meta["revision_ids"][2],
    )
    rev_id, _ = intake_outcome_followup(evidence_svc, principal, value=7.1, upstream_version="v2-corrected")
    corrected = svc.link_outcome(
        principal,
        forecast_id=fid,
        linkage_state=OutcomeLinkageState.OBSERVED,
        observed_hba1c=7.1,
        source_event_revision_id=rev_id,
        corrects_outcome_record_id=first["outcome_record_id"],
    )
    outcomes = svc._repo.list_outcomes(forecast_id=fid)
    assert len(outcomes) == 2
    evals_first = svc._repo.list_evaluations(outcome_record_id=first["outcome_record_id"])
    assert evals_first
    assert corrected["evaluation"]["brier_contribution"] is not None


def test_cohort_brier_excludes_not_yet_due(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp = meta["checkpoints"][0]
    issued = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    svc.link_outcome(
        principal,
        forecast_id=issued["forecast"]["forecast_id"],
        linkage_state=OutcomeLinkageState.NOT_YET_DUE,
    )
    cohort = svc.cohort_evaluation(principal)
    assert cohort["calibration"]["value"] is None
    assert cohort["calibration"]["unresolved_horizons_excluded"] >= 1


def test_access_revocation_redacts_inputs(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp = meta["checkpoints"][2]
    issued = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    fc = issued["forecast"]
    bids = fc["input_coverage"]["binding_ids"]
    hist = svc.list_forecast_history(
        principal, patient_id=PATIENT_FORECAST_DEMO, granted_binding_ids=set(bids[:-1])
    )
    redacted = [f for f in hist["forecasts"] if f.get("input_coverage", {}).get("redacted")]
    assert redacted


def test_policy_version_change_recorded(forecast_stack) -> None:
    svc, principal, meta = forecast_stack
    cp = meta["checkpoints"][1]
    svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp)
    alt_policy = ForecastPolicy(
        policy_version="medx.forecast_policy.v1.test",
        allowed_targets={SYNTHETIC_FORECAST_TARGET},
        allowed_producer_ids={"medx.synthetic_deterministic_predictor"},
        min_observation_count=1,
        fixed_horizon_days=FIXED_HORIZON_DAYS,
        abstain_on_unresolved_chain=True,
    )
    svc_alt = MedxForecastService(svc._evidence, policy=alt_policy)
    row = svc_alt.issue_forecast(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        evidence_checkpoint_commit_seq=cp,
        policy_version="medx.forecast_policy.v1.test",
        revision_cause=ForecastRevisionCause.POLICY_VERSION,
        force_reissue=True,
    )
    assert row["forecast"]["revision_cause"] == ForecastRevisionCause.POLICY_VERSION.value


def test_horizon_change_recorded(tmp_path: Path, forecast_stack) -> None:
    store = PatientEvidenceStore(tmp_path / "pet2.db")
    evidence = PatientEvidenceService(store)
    principal = MedxPrincipal(
        tenant_id=TENANT_FORECAST_DEMO,
        actor_id="clin-forecast",
        allowed_patient_ids=frozenset({PATIENT_FORECAST_DEMO}),
    )
    meta = seed_forecast_demo_patient(evidence, principal)
    policy_60 = ForecastPolicy(
        policy_version="medx.forecast_policy.horizon60",
        allowed_targets={SYNTHETIC_FORECAST_TARGET},
        allowed_producer_ids={"medx.synthetic_deterministic_predictor"},
        min_observation_count=1,
        fixed_horizon_days=60,
        abstain_on_unresolved_chain=True,
    )
    svc = MedxForecastService(evidence, policy=policy_60)
    cp = meta["checkpoints"][1]
    row = svc.issue_forecast(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        evidence_checkpoint_commit_seq=cp,
        horizon_days=60,
        policy_version="medx.forecast_policy.horizon60",
        revision_cause=ForecastRevisionCause.HORIZON_CHANGE,
        force_reissue=True,
    )
    assert row["forecast"]["horizon_days"] == 60
    assert row["forecast"]["revision_cause"] == ForecastRevisionCause.HORIZON_CHANGE.value
