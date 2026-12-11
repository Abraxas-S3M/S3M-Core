"""PET Personal Baseline — reconciliation, policy, replay, and API coverage."""

from __future__ import annotations

import os
import tempfile
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.pet.personal_baseline import PersonalBaselineEngine
from src.medical.pet.baseline_store import PetBaselineStore, get_pet_baseline_store
from src.medical.pet.personal_baseline_service import PersonalBaselineService, get_personal_baseline_service
from src.medical.pet.synthetic_hba1c import (
    corpus_pre_correction_checkpoint,
    corpus_without_bad_unit,
    demo_hba1c_observation_corpus,
)
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.dependencies import get_medx_workflow_principal, override_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture()
def pet_env(monkeypatch: pytest.MonkeyPatch) -> Generator[PersonalBaselineService, None, None]:
    get_personal_baseline_service.cache_clear()
    get_pet_baseline_store.cache_clear()
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "pet.sqlite3")
        monkeypatch.setenv("S3M_MEDX_DEMO_DB", db)
        reset_connection_cache()
        get_personal_baseline_service.cache_clear()
        get_pet_baseline_store.cache_clear()
        store = PetBaselineStore()
        svc = PersonalBaselineService(store=store)
        yield svc
        get_personal_baseline_service.cache_clear()
        get_pet_baseline_store.cache_clear()
        reset_connection_cache()


def _principal(
    *,
    patient_id: str,
    sources: set[str] | None = None,
) -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="pet-tester",
        tenant_id="test-tenant",
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({patient_id}),
        source_grants=frozenset(sources or {"medplum-lab", "hospital-feed-b"}),
        auth_source="test",
    )


def test_adequate_coverage_descriptive_stats(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-adequate"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    principal = _principal(patient_id=patient)
    result = pet_env.compute_and_persist(
        principal=principal,
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
        change_trigger="test",
    )
    assert result["status"] == "ok"
    assert result["stats"]["observation_count"] >= 3
    assert result["stats"]["median"]
    assert result["policy_version"] == "personal_baseline_hba1c_v1"
    assert result["source_revisions"]
    assert result["provenance"]["inference_executed"] is False
    assert any(
        ex["reason"] == "duplicate_cross_feed"
        for ex in result.get("excluded_observations") or []
    )


def test_sparse_coverage_abstains(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-sparse"
    obs = corpus_without_bad_unit(patient)[:2]
    pet_env.store.upsert_observations(obs)
    result = pet_env.compute_and_persist(
        principal=_principal(patient_id=patient),
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
    )
    assert result["status"] == "abstain"
    assert result["abstain_reason"] == "sparse_input"
    assert result["coverage"]["sparse_input"] is True


def test_incompatible_units_abstain(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-units"
    pet_env.store.upsert_observations(demo_hba1c_observation_corpus(patient))
    result = pet_env.compute_and_persist(
        principal=_principal(patient_id=patient),
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
    )
    assert result["status"] == "abstain"
    assert "incompatible_units" in (result["abstain_reason"] or "")


def test_device_change_annotated_in_coverage(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-device"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    result = pet_env.compute_and_persist(
        principal=_principal(patient_id=patient),
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
    )
    assert result["status"] == "ok"
    assert result["coverage"]["method_device_split"] is True
    assert len(result["series_segments"]) >= 2


def test_late_arriving_observation_included_at_later_checkpoint(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-late"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    early = pet_env.compute_and_persist(
        principal=_principal(patient_id=patient),
        patient_id=patient,
        checkpoint_at="2024-01-20T12:00:00+00:00",
    )
    late = pet_env.compute_and_persist(
        principal=_principal(patient_id=patient),
        patient_id=patient,
        checkpoint_at="2024-03-01T12:00:00+00:00",
    )
    early_count = early["stats"]["observation_count"] if early.get("stats") else 0
    late_count = late["stats"]["observation_count"] if late.get("stats") else 0
    assert late_count >= early_count


def test_correction_changes_baseline_with_explanation(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-correct"
    pet_env.store.upsert_observations(corpus_pre_correction_checkpoint(patient))
    principal = _principal(patient_id=patient)
    before = pet_env.compute_and_persist(
        principal=principal,
        patient_id=patient,
        checkpoint_at="2024-02-01T12:00:00+00:00",
        change_trigger="pre_correction",
        use_prior=False,
    )
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    after = pet_env.compute_and_persist(
        principal=principal,
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
        change_trigger="value_correction",
    )
    assert before["status"] == "ok"
    assert after["status"] == "ok"
    assert after["change_explanation"] is not None
    assert after["change_explanation"]["revised_observations"]
    assert after["change_explanation"]["change_brief_hint"]["reuse_change_brief"] is True
    assert before["stats"]["median"] != after["stats"]["median"]


def test_withdrawn_and_duplicate_rules(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-exclusions"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    result = pet_env.compute_and_persist(
        principal=_principal(patient_id=patient),
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
    )
    reasons = {ex["reason"] for ex in result["excluded_observations"]}
    assert "entered_in_error" in reasons
    assert "duplicate_cross_feed" in reasons


def test_revoked_source_grant_excludes_observations(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-grant"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    denied = MedxWorkflowPrincipal(
        actor_id="pet-denied",
        tenant_id="test-tenant",
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({patient}),
        source_grants=frozenset({"hospital-feed-b"}),
        auth_source="test",
    )
    result = pet_env.compute_and_persist(
        principal=denied,
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
    )
    assert any(
        ex["reason"] == "source_grant_denied" and ex["observation"]["source_id"] == "medplum-lab"
        for ex in result["excluded_observations"]
    )
    evidence = pet_env.evidence_for_revision(
        principal=denied, patient_id=patient, revision_id="hba1c-2023-01-r1"
    )
    assert evidence is not None
    assert evidence["access"] == "denied"


def test_historical_replay_by_content_hash(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-replay"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    principal = _principal(patient_id=patient)
    first = pet_env.compute_and_persist(
        principal=principal,
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
        use_prior=False,
    )
    replayed = pet_env.replay_snapshot(
        principal=principal,
        patient_id=patient,
        content_hash=first["content_hash"],
        measurement_code="4548-4",
    )
    assert replayed is not None
    assert replayed["content_hash"] == first["content_hash"]
    assert replayed["stats"] == first["stats"]


def test_timeline_integration_lists_baseline(pet_env: PersonalBaselineService) -> None:
    patient = "syn-pet-timeline"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    principal = _principal(patient_id=patient)
    pet_env.compute_and_persist(
        principal=principal,
        patient_id=patient,
        checkpoint_at="2024-06-01T12:00:00+00:00",
    )
    items = pet_env.timeline_payload(principal=principal, patient_id=patient)
    assert items
    assert items[0]["record_type"] == "pet_personal_baseline"
    assert items[0]["chart"]["points"]


def test_workflow_api_personal_baseline_route(pet_env: PersonalBaselineService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    patient = "syn-pet-api"
    pet_env.store.upsert_observations(corpus_without_bad_unit(patient))
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(
        _principal(patient_id=patient)
    )
    try:
        client = TestClient(app)
        resp = client.get(
            f"/api/medx/workflow/patients/{patient}/personal-baseline",
            params={"checkpoint_at": "2024-06-01T12:00:00+00:00"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        replay = client.get(
            f"/api/medx/workflow/patients/{patient}/personal-baseline/replay/{body['content_hash']}"
        )
        assert replay.status_code == 200
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_engine_deterministic_median() -> None:
    patient = "det"
    engine = PersonalBaselineEngine()
    obs = corpus_without_bad_unit(patient)
    principal_allow = lambda _s: True
    a = engine.compute(
        patient_id=patient,
        observations=obs,
        checkpoint_at="2024-06-01T12:00:00+00:00",
        allows_source=principal_allow,
    )
    b = engine.compute(
        patient_id=patient,
        observations=obs,
        checkpoint_at="2024-06-01T12:00:00+00:00",
        allows_source=principal_allow,
    )
    assert a.content_hash == b.content_hash
    assert a.stats == b.stats
