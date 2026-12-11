"""Versioned site terminology and unit mapping — synthetic MEDX connector acceptance."""

from __future__ import annotations

import os
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

import pytest

from src.medical.fhir.terminology.fixtures import catalog_summary, load_mapping_registry, release_by_id
from src.medical.fhir.terminology.mapper import (
    extract_original_from_observation,
    map_original_field,
)
from src.medical.fhir.terminology.models import OriginalFieldSnapshot
from src.medical.fhir.terminology.operator_view import operator_conversion_view
from src.medical.fhir.terminology.service import SiteTerminologyMappingService
from src.medical.fhir.terminology.store import TerminologyMappingStore, clear_terminology_store_singleton
from src.medical.pet.analysis_policy import load_personal_baseline_policy
from src.medical.pet.baseline_store import PetBaselineStore
from src.medical.pet.personal_baseline import PersonalBaselineEngine
from src.medical.pet.personal_baseline_service import PersonalBaselineService
from src.medical.workflow.db import migrate_schema, reset_connection_cache
from src.medical.workflow.principal import MedxWorkflowPrincipal


PATIENT = "patient-term-mapping-demo"
CHECKPOINT = "2026-06-01T12:00:00Z"
RELEASE_V1 = "site-term-2026.01.1"
RELEASE_V2 = "site-term-2026.02.1"

POLICY = Path(__file__).resolve().parents[2] / "configs/medical/medx_personal_baseline_creatinine_policy.yaml"


def _obs_resource(
    *,
    obs_id: str,
    code: str,
    system: str,
    display: str,
    value: float,
    unit: str,
    method: str,
    effective: str,
) -> Dict[str, Any]:
    return {
        "resourceType": "Observation",
        "id": obs_id,
        "status": "final",
        "code": {"coding": [{"system": system, "code": code, "display": display}]},
        "method": {"coding": [{"code": method}]},
        "effectiveDateTime": effective,
        "valueQuantity": {"value": value, "unit": unit},
    }


def _report_resource(*, report_id: str, code: str, system: str) -> Dict[str, Any]:
    return {
        "resourceType": "DiagnosticReport",
        "id": report_id,
        "status": "final",
        "code": {"coding": [{"system": system, "code": code, "display": "Local CT Chest"}]},
        "conclusion": "SYNTHETIC — no acute process.",
    }


def _alpha_creatinine_series() -> List[Dict[str, Any]]:
    return [
        _obs_resource(
            obs_id="a1",
            code="SITE-LAB-CREAT-01",
            system="urn:medx:synthetic:local-lab:alpha",
            display="Creatinine local",
            value=1.0,
            unit="mg/dL",
            method="enzymatic",
            effective="2026-03-01T10:00:00Z",
        ),
        _obs_resource(
            obs_id="a2",
            code="SITE-LAB-CREAT-01",
            system="urn:medx:synthetic:local-lab:alpha",
            display="Creatinine local",
            value=1.05,
            unit="mg/dL",
            method="enzymatic",
            effective="2026-04-01T10:00:00Z",
        ),
        _obs_resource(
            obs_id="a3",
            code="SITE-LAB-CREAT-01",
            system="urn:medx:synthetic:local-lab:alpha",
            display="Creatinine local",
            value=1.02,
            unit="mg/dL",
            method="enzymatic",
            effective="2026-05-01T10:00:00Z",
        ),
    ]


def _beta_creatinine_obs() -> Dict[str, Any]:
    return _obs_resource(
        obs_id="b1",
        code="SITE-LAB-CREAT-01",
        system="urn:medx:synthetic:local-lab:beta",
        display="Creatinine local beta",
        value=11.31,
        unit="umol/L",
        method="enzymatic",
        effective="2026-05-15T10:00:00Z",
    )


@pytest.fixture()
def term_env(monkeypatch: pytest.MonkeyPatch):
    clear_terminology_store_singleton()
    load_mapping_registry.cache_clear()
    with tempfile.TemporaryDirectory() as tmp:
        term_db = os.path.join(tmp, "terminology.db")
        workflow_db = os.path.join(tmp, "workflow.db")
        monkeypatch.setenv("S3M_MEDX_TERMINOLOGY_DB", term_db)
        monkeypatch.setenv("S3M_MEDX_DEMO_DB", workflow_db)
        reset_connection_cache()
        migrate_schema()
        store = TerminologyMappingStore(db_path=term_db)
        svc = SiteTerminologyMappingService(store=store)
        svc.bootstrap_registry()
        yield svc, store
        clear_terminology_store_singleton()
        reset_connection_cache()


def _principal() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="term-tester",
        tenant_id="tenant-medx-local-pilot",
        capabilities=frozenset(),
        patient_grants=frozenset({PATIENT}),
        source_grants=frozenset({"terminology-mapped", "medplum_synthetic_staging", "hospital_sim_site_beta"}),
        auth_source="test",
    )


def test_registry_catalog_digest() -> None:
    catalog = catalog_summary()
    assert len(catalog["registry_sha256"]) == 64
    assert RELEASE_V1 in catalog


def test_missing_mapping_unmapped(term_env) -> None:
    svc, _store = term_env
    release = release_by_id(RELEASE_V1)
    assert release is not None
    original = OriginalFieldSnapshot(
        code="SITE-UNKNOWN",
        code_namespace="urn:medx:synthetic:local-lab:alpha",
        label="unknown",
        value=1.0,
        unit="mg/dL",
        method="enzymatic",
    )
    derived = map_original_field(
        revision_key="Observation/unknown/1",
        resource_type="Observation",
        patient_binding_id=PATIENT,
        site_id="site-synthetic-hospital-01",
        original=original,
        release=release,
        intake_key="intake-1",
    )
    assert derived.status == "unmapped"


def test_conflicting_code_system_incompatible(term_env) -> None:
    svc, _store = term_env
    release = release_by_id(RELEASE_V1)
    assert release is not None
    resource = _obs_resource(
        obs_id="conflict",
        code="SITE-LAB-CREAT-01",
        system="urn:wrong:system",
        display="x",
        value=1.0,
        unit="mg/dL",
        method="enzymatic",
        effective="2026-01-01T10:00:00Z",
    )
    original = extract_original_from_observation(resource)
    derived = map_original_field(
        revision_key="Observation/conflict/1",
        resource_type="Observation",
        patient_binding_id=PATIENT,
        site_id="site-synthetic-hospital-01",
        original=original,
        release=release,
        intake_key="intake-conflict",
    )
    assert derived.status == "unmapped"


def test_incompatible_method(term_env) -> None:
    release = release_by_id(RELEASE_V1)
    assert release is not None
    resource = _obs_resource(
        obs_id="method",
        code="SITE-LAB-CREAT-01",
        system="urn:medx:synthetic:local-lab:beta",
        display="x",
        value=90.0,
        unit="umol/L",
        method="unsupported-assay",
        effective="2026-01-01T10:00:00Z",
    )
    derived = map_original_field(
        revision_key="Observation/method/1",
        resource_type="Observation",
        patient_binding_id=PATIENT,
        site_id="site-synthetic-hospital-02",
        original=extract_original_from_observation(resource),
        release=release,
        intake_key="intake-method",
    )
    assert derived.status == "incompatible_method"


def test_incompatible_units(term_env) -> None:
    release = release_by_id(RELEASE_V1)
    assert release is not None
    resource = _obs_resource(
        obs_id="units",
        code="SITE-LAB-CREAT-01",
        system="urn:medx:synthetic:local-lab:alpha",
        display="x",
        value=1.0,
        unit="mmol/L",
        method="enzymatic",
        effective="2026-01-01T10:00:00Z",
    )
    derived = map_original_field(
        revision_key="Observation/units/1",
        resource_type="Observation",
        patient_binding_id=PATIENT,
        site_id="site-synthetic-hospital-01",
        original=extract_original_from_observation(resource),
        release=release,
        intake_key="intake-units",
    )
    assert derived.status == "incompatible_units"


def test_rounding_boundary(term_env) -> None:
    release = release_by_id(RELEASE_V1)
    assert release is not None
    resource = _obs_resource(
        obs_id="round",
        code="SITE-LAB-CREAT-01",
        system="urn:medx:synthetic:local-lab:alpha",
        display="x",
        value=1.00495,
        unit="mg/dL",
        method="enzymatic",
        effective="2026-01-01T10:00:00Z",
    )
    derived = map_original_field(
        revision_key="Observation/round/1",
        resource_type="Observation",
        patient_binding_id=PATIENT,
        site_id="site-synthetic-hospital-01",
        original=extract_original_from_observation(resource),
        release=release,
        intake_key="intake-round",
    )
    assert derived.status == "mapped"
    assert derived.canonical_value == pytest.approx(0.011, abs=1e-4)


def test_two_site_imaging_category_mapped(term_env) -> None:
    svc, _store = term_env
    alpha = _report_resource(
        report_id="rad-a",
        code="SITE-RAD-CT-CHEST",
        system="urn:medx:synthetic:local-rad:alpha",
    )
    beta = _report_resource(
        report_id="rad-b",
        code="SITE-RAD-CT-CHEST",
        system="urn:medx:synthetic:local-rad:beta",
    )
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V1),
        resources=[alpha],
        source_adapter_id="medplum_synthetic_staging",
        intake_key="intake-alpha-rad",
    )
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V1),
        resources=[beta],
        source_adapter_id="hospital_sim_site_beta",
        intake_key="intake-beta-rad",
    )
    rows = _store.list_derived_for_release(RELEASE_V1, patient_id=PATIENT)
    imaging = [r for r in rows if r.get("resource_type") == "DiagnosticReport"]
    assert len(imaging) == 2
    assert all(r["status"] == "mapped" for r in imaging)
    assert all(r["canonical_code"] == "24627-2" for r in imaging)


def test_cross_site_comparability_changes_after_mapping_correction(term_env) -> None:
    svc, _store = term_env
    alpha_resources = _alpha_creatinine_series()
    beta_resource = _beta_creatinine_obs()

    corpora_v1 = {
        "alpha": svc.remap_patient_for_release(
            patient_binding_id=PATIENT,
            release=release_by_id(RELEASE_V1),
            resources=alpha_resources,
            source_adapter_id="medplum_synthetic_staging",
            intake_key="intake-v1-alpha",
        ),
        "beta": svc.remap_patient_for_release(
            patient_binding_id=PATIENT,
            release=release_by_id(RELEASE_V1),
            resources=[beta_resource],
            source_adapter_id="hospital_sim_site_beta",
            intake_key="intake-v1-beta",
        ),
    }
    matrix_v1 = svc.comparability_matrix(RELEASE_V1, PATIENT)
    assert matrix_v1
    assert matrix_v1[0]["comparability"] == "not_comparable"

    corpora_v2 = {
        "alpha": svc.remap_patient_for_release(
            patient_binding_id=PATIENT,
            release=release_by_id(RELEASE_V2),
            resources=alpha_resources,
            source_adapter_id="medplum_synthetic_staging",
            intake_key="intake-v2-alpha",
        ),
        "beta": svc.remap_patient_for_release(
            patient_binding_id=PATIENT,
            release=release_by_id(RELEASE_V2),
            resources=[beta_resource],
            source_adapter_id="hospital_sim_site_beta",
            intake_key="intake-v2-beta",
        ),
    }
    matrix_v2 = svc.comparability_matrix(RELEASE_V2, PATIENT)
    assert matrix_v2[0]["comparability"] == "comparable"
    del corpora_v1, corpora_v2


def _baseline_median(svc: SiteTerminologyMappingService, release_id: str, resources_split) -> str | None:
    alpha_resources, beta_resource = resources_split
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(release_id),
        resources=alpha_resources,
        source_adapter_id="medplum_synthetic_staging",
        intake_key=f"baseline-{release_id}-a",
    )
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(release_id),
        resources=[beta_resource],
        source_adapter_id="hospital_sim_site_beta",
        intake_key=f"baseline-{release_id}-b",
    )
    policy = load_personal_baseline_policy(POLICY)
    engine = PersonalBaselineEngine(policy=policy)
    payloads = svc._store.list_derived_for_release(release_id, patient_id=PATIENT)
    derived = [svc._payload_derived(p) for p in payloads if p.get("resource_type") == "Observation"]
    from src.medical.fhir.terminology.observation_materializer import materialize_mapped_observations

    obs = materialize_mapped_observations(derived, source_id="terminology-mapped", received_at=CHECKPOINT)
    result = engine.compute(
        patient_id=PATIENT,
        observations=obs,
        measurement_code="2160-0",
        checkpoint_at=CHECKPOINT,
        allows_source=lambda _s: True,
        change_trigger="test",
    )
    assert result.status == "ok"
    return str(result.stats["median"]) if result.stats else None


def test_trend_changes_after_mapping_correction_and_exact_replay(term_env) -> None:
    svc, _store = term_env
    split = (_alpha_creatinine_series(), _beta_creatinine_obs())
    median_v1 = _baseline_median(svc, RELEASE_V1, split)
    median_v2 = _baseline_median(svc, RELEASE_V2, split)
    assert median_v1 != median_v2

    policy = load_personal_baseline_policy(POLICY)
    engine = PersonalBaselineEngine(policy=policy)
    pet = PetBaselineStore()
    payloads_v1 = svc._store.list_derived_for_release(RELEASE_V1, patient_id=PATIENT)
    derived_v1 = [svc._payload_derived(p) for p in payloads_v1 if p.get("resource_type") == "Observation"]
    from src.medical.fhir.terminology.observation_materializer import materialize_mapped_observations

    obs_v1 = materialize_mapped_observations(
        derived_v1, source_id="terminology-mapped", received_at=CHECKPOINT
    )
    result_v1 = engine.compute(
        patient_id=PATIENT,
        observations=obs_v1,
        measurement_code="2160-0",
        checkpoint_at=CHECKPOINT,
        allows_source=lambda _s: True,
    )
    svc._store.preserve_computation(
        record_id="rec-v1",
        computation_kind="personal_baseline",
        patient_id=PATIENT,
        mapping_release_id=RELEASE_V1,
        content_hash=result_v1.content_hash,
        payload=result_v1.to_dict(),
    )
    replay = svc.replay_baseline(
        patient_id=PATIENT, mapping_release_id=RELEASE_V1, content_hash=result_v1.content_hash
    )
    assert replay is not None
    assert replay["stats"]["median"] == result_v1.stats["median"]
    assert Decimal(str(replay["stats"]["median"])) == Decimal(median_v1)


def test_dry_run_reports_impacts(term_env) -> None:
    svc, _store = term_env
    split = (_alpha_creatinine_series(), _beta_creatinine_obs())
    _baseline_median(svc, RELEASE_V1, split)
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V2),
        resources=split[0],
        source_adapter_id="medplum_synthetic_staging",
        intake_key="dry-run-alpha-v2",
    )
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V2),
        resources=[split[1]],
        source_adapter_id="hospital_sim_site_beta",
        intake_key="dry-run-beta-v2",
    )
    out = svc.dry_run_release(RELEASE_V2, patient_id=PATIENT)
    report = out["report"]
    assert report["candidate_release_id"] == RELEASE_V2
    assert report["baseline_impacts"] or report["newly_comparable"] or report["status_changes"]


def test_approved_activation_reprocesses_scope(term_env) -> None:
    svc, _store = term_env
    split = (_alpha_creatinine_series(), _beta_creatinine_obs())
    _baseline_median(svc, RELEASE_V1, split)
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V2),
        resources=split[0],
        source_adapter_id="medplum_synthetic_staging",
        intake_key="activate-v2-alpha",
    )
    svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V2),
        resources=[split[1]],
        source_adapter_id="hospital_sim_site_beta",
        intake_key="activate-v2-beta",
    )
    principal = _principal()
    dry = svc.dry_run_release(RELEASE_V2, patient_id=PATIENT)
    activation = svc.approve_activation(
        release_id=RELEASE_V2,
        approved_by="curator-test",
        scope={
            "patient_binding_ids": [PATIENT],
            "checkpoint_at": CHECKPOINT,
            "prior_release_id": RELEASE_V1,
        },
        principal=principal,
        dry_run_digest_value=dry["dry_run_digest"],
    )
    assert activation["release_id"] == RELEASE_V2
    assert activation["reprocess"]["baseline_recomputes"]


def test_repeated_activation_idempotent_release(term_env) -> None:
    svc, _store = term_env
    principal = _principal()
    scope = {"patient_binding_ids": [PATIENT], "checkpoint_at": CHECKPOINT, "prior_release_id": RELEASE_V1}
    svc.approve_activation(
        release_id=RELEASE_V2,
        approved_by="curator-test",
        scope=scope,
        principal=principal,
    )
    again = svc.approve_activation(
        release_id=RELEASE_V2,
        approved_by="curator-test",
        scope=scope,
        principal=principal,
    )
    assert again["activation_id"]
    assert _store.active_release_id("medx_local_pilot") == RELEASE_V2


def test_operator_view_distinguishes_source_correction_vs_rule_change(term_env) -> None:
    svc, _store = term_env
    release = release_by_id(RELEASE_V1)
    assert release is not None
    resource = _alpha_creatinine_series()[0]
    derived = svc.apply_resource(
        resource=resource,
        source_adapter_id="medplum_synthetic_staging",
        patient_binding_id=PATIENT,
        intake_key="op-view",
        release=release,
    )
    assert derived is not None
    rule_view = operator_conversion_view(derived, prior_rule_id="other-rule")
    assert rule_view["change_kind"] == "mapping_rule_change"
    source_view = operator_conversion_view(
        derived, corrected_source_revision_key="Observation/other/2"
    )
    assert source_view["change_kind"] == "corrected_source"


def test_late_mapping_update_reprocess(term_env) -> None:
    svc, _store = term_env
    alpha_only = _alpha_creatinine_series()
    _baseline_median(svc, RELEASE_V1, (alpha_only, _beta_creatinine_obs()))
    late_rows = svc.remap_patient_for_release(
        patient_binding_id=PATIENT,
        release=release_by_id(RELEASE_V2),
        resources=alpha_only + [_beta_creatinine_obs()],
        source_adapter_id="hospital_sim_site_beta",
        intake_key="late-beta",
    )
    assert late_rows


def test_ambiguous_rule_state(term_env) -> None:
    release = release_by_id(RELEASE_V1)
    assert release is not None
    duplicate_rules_release = type(release)(
        release_id=release.release_id,
        release_version=release.release_version,
        effective_date=release.effective_date,
        review_state=release.review_state,
        content_note=release.content_note,
        rules=release.rules + release.rules[:1],
        contract_version=release.contract_version,
        registry_digest_sha256=release.registry_digest_sha256,
    )
    original = OriginalFieldSnapshot(
        code="SITE-LAB-CREAT-01",
        code_namespace="urn:medx:synthetic:local-lab:alpha",
        label="dup",
        value=1.0,
        unit="mg/dL",
        method="enzymatic",
    )
    derived = map_original_field(
        revision_key="Observation/dup/1",
        resource_type="Observation",
        patient_binding_id=PATIENT,
        site_id="site-synthetic-hospital-01",
        original=original,
        release=duplicate_rules_release,
        intake_key="ambig",
    )
    assert derived.status == "ambiguous"
