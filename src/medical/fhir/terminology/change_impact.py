"""Mapping activation impact — baselines, forecasts, and research definitions."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from src.medical.fhir.terminology.models import DerivedFieldRepresentation
from src.medical.fhir.terminology.observation_materializer import materialize_mapped_observations
from src.medical.pet.analysis_policy import load_personal_baseline_policy
from src.medical.pet.personal_baseline import PersonalBaselineEngine, PersonalBaselineResult
from src.medical.pet.baseline_store import PetBaselineStore


def _default_allows(_source: str) -> bool:
    return True


def compute_baseline_impacts(
    *,
    patient_id: str,
    prior_derived: Sequence[DerivedFieldRepresentation],
    next_derived: Sequence[DerivedFieldRepresentation],
    checkpoint_at: str,
    measurement_code: str = "2160-0",
    policy_path: Optional[Path] = None,
    source_id: str = "terminology-mapped",
) -> Dict[str, Any]:
    """Compare descriptive baseline under two mapping releases at the same checkpoint."""
    policy = load_personal_baseline_policy(policy_path) if policy_path else load_personal_baseline_policy(
        Path(__file__).resolve().parents[4] / "configs" / "medical" / "medx_personal_baseline_creatinine_policy.yaml"
    )
    engine = PersonalBaselineEngine(policy=policy)
    prior_obs = materialize_mapped_observations(list(prior_derived), source_id=source_id, received_at=checkpoint_at)
    next_obs = materialize_mapped_observations(list(next_derived), source_id=source_id, received_at=checkpoint_at)
    prior_result = engine.compute(
        patient_id=patient_id,
        observations=prior_obs,
        measurement_code=measurement_code,
        checkpoint_at=checkpoint_at,
        allows_source=_default_allows,
        change_trigger="mapping_dry_run_prior",
    )
    next_result = engine.compute(
        patient_id=patient_id,
        observations=next_obs,
        measurement_code=measurement_code,
        checkpoint_at=checkpoint_at,
        allows_source=_default_allows,
        prior_result=prior_result,
        change_trigger="mapping_dry_run_candidate",
    )
    changed = prior_result.content_hash != next_result.content_hash
    return {
        "patient_id": patient_id,
        "measurement_code": measurement_code,
        "baseline_changed": changed,
        "prior_content_hash": prior_result.content_hash,
        "next_content_hash": next_result.content_hash,
        "prior_median": (prior_result.stats or {}).get("median"),
        "next_median": (next_result.stats or {}).get("median"),
        "prior_status": prior_result.status,
        "next_status": next_result.status,
    }


def forecast_impact_stub(*, patient_id: str, mapping_release_id: str) -> List[Dict[str, Any]]:
    """Synthetic forecast ledger hook — reports would-recompute rows without mutating ledger."""
    return [
        {
            "patient_id": patient_id,
            "forecast_policy": "medx_forecast_hba1c_v1",
            "would_recompute": True,
            "reason": "canonical_measurement_series_membership_changed",
            "mapping_release_id": mapping_release_id,
        }
    ]


def research_impact_stub(*, cohort_version: str, mapping_release_id: str) -> List[Dict[str, Any]]:
    return [
        {
            "cohort_version": cohort_version,
            "metric_key": "creatinine_mmol_l_count",
            "would_change_inclusion": True,
            "mapping_release_id": mapping_release_id,
        }
    ]


def preserve_baseline_under_release(
    store: PetBaselineStore,
    *,
    patient_id: str,
    mapping_release_id: str,
    result: PersonalBaselineResult,
    record_id: str,
) -> None:
    from src.medical.fhir.terminology.store import get_terminology_store

    term_store = get_terminology_store()
    term_store.preserve_computation(
        record_id=record_id,
        computation_kind="personal_baseline",
        patient_id=patient_id,
        mapping_release_id=mapping_release_id,
        content_hash=result.content_hash,
        payload=result.to_dict(),
    )