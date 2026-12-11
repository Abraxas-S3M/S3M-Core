"""MEDX evidence arbitration over validated specialist outputs (synthetic radiology batch)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.handoff.arbitration_engine import arbitrate_batch, compare_claim_pair
from src.medical.handoff.arbitration_policy import compare_measurement_quantities
from src.medical.handoff.arbitration_service import (
    EvidenceArbitrationService,
    clear_evidence_arbitration_service_cache,
    validated_output_from_dict,
)
from src.medical.handoff.claim_types import (
    ClaimRelationship,
    EvidenceLocator,
    MedxStructuredClaimType,
    StructuredClaim,
)
from src.medical.handoff.radiology_arbitration_fixture import (
    CHECKPOINT,
    SYNTHETIC_BATCH_ID,
    SYNTHETIC_PATIENT,
    build_synthetic_radiology_amendment_batch,
)
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def medx_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "arb.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    clear_medx_store_singleton()
    clear_evidence_arbitration_service_cache()
    yield db
    clear_medx_store_singleton()
    clear_evidence_arbitration_service_cache()


@pytest.fixture
def svc(medx_db: Path) -> EvidenceArbitrationService:
    return EvidenceArbitrationService(MedxPersistenceStore(medx_db))


@pytest.fixture
def clinician() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="clin-1",
        tenant_id="tenant-a",
        capabilities=frozenset(
            {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.IMPORT}
        ),
        patient_grants=frozenset({SYNTHETIC_PATIENT, "patient-*"}),
        source_grants=frozenset(
            {"synthetic-radiology-pacs", "synthetic-ris-measurement"}
        ),
        auth_source="test",
    )


@pytest.fixture
def single_source_viewer() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="clin-partial",
        tenant_id="tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({SYNTHETIC_PATIENT}),
        source_grants=frozenset({"synthetic-radiology-pacs"}),
        auth_source="test",
    )


def _register_fixture_batch(svc: EvidenceArbitrationService, tenant: str = "tenant-a") -> None:
    outputs, keys, subjects = build_synthetic_radiology_amendment_batch(tenant_id=tenant)
    svc.register_batch(
        tenant_id=tenant,
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        checkpoint=CHECKPOINT,
        outputs=[validated_output_from_dict(o) for o in outputs],
        snapshot_revision_keys=keys,
        task_required_subjects=subjects,
    )


def test_schema_version_includes_arbitration_tables(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    assert store.schema_version() == CURRENT_SCHEMA_VERSION
    store.close()


def test_synthetic_radiology_measurement_disagreement(svc: EvidenceArbitrationService) -> None:
    _register_fixture_batch(svc)
    out = svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    assert out["comparisons_materialized"] >= 2
    store = svc._store
    rows = store.list_arbitration_comparisons(
        tenant_id="tenant-a",
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        status="draft",
    )
    size_row = next(r for r in rows if "RUL_nodule_diameter" in r["payload_json"])
    import json

    payload = json.loads(size_row["payload_json"])
    assert payload["relationship"] == ClaimRelationship.SUBSTANTIVE_DISAGREEMENT.value
    assert payload["clinical_truth_selected"] is False
    assert payload["quantity_detail"]["contradiction"]


def test_same_source_follow_up_interval_not_independent_corroboration(
    svc: EvidenceArbitrationService,
) -> None:
    _register_fixture_batch(svc)
    svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    rows = svc._store.list_arbitration_comparisons(
        tenant_id="tenant-a",
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        status="draft",
    )
    import json

    interval = next(
        r
        for r in rows
        if "RUL_nodule_ct_follow_up" in r["payload_json"]
        and "follow_up_interval" in r["payload_json"]
    )
    payload = json.loads(interval["payload_json"])
    assert payload["relationship"] == ClaimRelationship.SHARED_SOURCE.value
    assert payload["shared_source_dependency"] is True


def test_incompatible_units_incomparable() -> None:
    res, _ = compare_measurement_quantities(
        {"value": 6, "unit": "mm"},
        {"value": 5, "unit": "%"},
        subject="test",
    )
    assert res == "incompatible_units"


def test_contradictory_units_mm_vs_cm_converted() -> None:
    res, detail = compare_measurement_quantities(
        {"value": 0.6, "unit": "cm"},
        {"value": 6, "unit": "mm"},
        subject="nodule",
    )
    assert res == "comparable_converted"
    assert "normalized_mm" in detail


def test_producer_abstention() -> None:
    loc = EvidenceLocator(
        source_id="s1",
        source_revision_key="rev-1",
        resource_type="Observation",
        resource_id="o1",
        path="Observation/o1",
    )
    left = StructuredClaim(
        claim_id="l",
        claim_type=MedxStructuredClaimType.TEXT_INTERPRETATION,
        subject="s",
        producer_id="p1",
        producer_version="1",
        locator=loc,
        assertion_text="a",
        abstained=True,
        abstention_reason="insufficient_context",
    )
    right = StructuredClaim(
        claim_id="r",
        claim_type=MedxStructuredClaimType.TEXT_INTERPRETATION,
        subject="s",
        producer_id="p2",
        producer_version="1",
        locator=loc,
        assertion_text="b",
    )
    cand = compare_claim_pair(
        left,
        right,
        batch_id="b",
        checkpoint="cp",
        snapshot_revision_keys={"rev-1"},
        task_required_subjects=set(),
    )
    assert cand.relationship == ClaimRelationship.PRODUCER_ABSTENTION


def test_missing_evidence_when_snapshot_incomplete() -> None:
    loc = EvidenceLocator(
        source_id="s1",
        source_revision_key="missing-rev",
        resource_type="Observation",
        resource_id="o1",
        path="Observation/o1",
    )
    a = StructuredClaim(
        claim_id="a",
        claim_type=MedxStructuredClaimType.MEASUREMENT_QUANTITY,
        subject="x",
        producer_id="p1",
        producer_version="1",
        locator=loc,
        assertion_text="6 mm",
        observed_value={"value": 6, "unit": "mm"},
    )
    b = StructuredClaim(
        claim_id="b",
        claim_type=MedxStructuredClaimType.MEASUREMENT_QUANTITY,
        subject="x",
        producer_id="p2",
        producer_version="1",
        locator=loc,
        assertion_text="8 mm",
        observed_value={"value": 8, "unit": "mm"},
    )
    cand = compare_claim_pair(
        a,
        b,
        batch_id="b",
        checkpoint="cp",
        snapshot_revision_keys=set(),
        task_required_subjects={"x"},
    )
    assert cand.relationship == ClaimRelationship.MISSING_EVIDENCE


def test_temporal_observation_different_effective_time() -> None:
    loc_a = EvidenceLocator(
        source_id="s1",
        source_revision_key="rev-a",
        resource_type="Observation",
        resource_id="o1",
        path="Observation/o1",
    )
    loc_b = EvidenceLocator(
        source_id="s2",
        source_revision_key="rev-b",
        resource_type="Observation",
        resource_id="o2",
        path="Observation/o2",
    )
    a = StructuredClaim(
        claim_id="a",
        claim_type=MedxStructuredClaimType.TEMPORAL_OBSERVATION,
        subject="glucose",
        producer_id="p1",
        producer_version="1",
        locator=loc_a,
        assertion_text="fasting glucose elevated",
        time_window={"effective": "2026-01-01T08:00:00Z"},
    )
    b = StructuredClaim(
        claim_id="b",
        claim_type=MedxStructuredClaimType.TEMPORAL_OBSERVATION,
        subject="glucose",
        producer_id="p2",
        producer_version="1",
        locator=loc_b,
        assertion_text="fasting glucose elevated",
        time_window={"effective": "2026-01-02T08:00:00Z"},
    )
    cand = compare_claim_pair(
        a,
        b,
        batch_id="b",
        checkpoint="cp",
        snapshot_revision_keys={"rev-a", "rev-b"},
        task_required_subjects=set(),
    )
    assert cand.relationship == ClaimRelationship.SUBSTANTIVE_DISAGREEMENT
    assert cand.grouping_reason == "observation_effective_time_differs"


def test_arbitration_retry_idempotent(svc: EvidenceArbitrationService) -> None:
    _register_fixture_batch(svc)
    first = svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    second = svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    assert first["comparisons_materialized"] == second["comparisons_materialized"]
    rows = svc._store.list_arbitration_comparisons(
        tenant_id="tenant-a",
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        status="draft",
    )
    ids = [r["comparison_id"] for r in rows]
    assert len(ids) == len(set(ids))


def test_viewer_with_single_source_grant_gets_partial_withhold(
    svc: EvidenceArbitrationService, single_source_viewer: MedxWorkflowPrincipal
) -> None:
    _register_fixture_batch(svc)
    svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    rows = svc._store.list_arbitration_comparisons(
        tenant_id="tenant-a",
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        status="draft",
    )
    import json

    size = next(r for r in rows if "RUL_nodule_diameter" in r["payload_json"])
    view = svc.get_comparison_for_review(
        principal=single_source_viewer, comparison_id=size["comparison_id"]
    )
    assert view["arbitration"]["comparison_withheld_partial"] is True
    assert "synthetic-ris-measurement" in view["arbitration"]["withheld_source_ids"]


def test_clinician_can_resolve_dispute_with_both_passages(
    svc: EvidenceArbitrationService, clinician: MedxWorkflowPrincipal
) -> None:
    _register_fixture_batch(svc)
    svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    rows = svc._store.list_arbitration_comparisons(
        tenant_id="tenant-a",
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        status="draft",
    )
    size = next(r for r in rows if "RUL_nodule_diameter" in r["payload_json"])
    view = svc.get_comparison_for_review(principal=clinician, comparison_id=size["comparison_id"])
    resolution = view["clinician_resolution"]
    assert resolution["open_both_passages_to_resolve"] is True
    assert len(resolution["passages"]) == 2


def test_authorize_produces_record_not_clinical_truth(
    svc: EvidenceArbitrationService, clinician: MedxWorkflowPrincipal
) -> None:
    _register_fixture_batch(svc)
    svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    row = svc._store.list_arbitration_comparisons(
        tenant_id="tenant-a",
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        status="draft",
    )[0]
    auth = svc.authorize_comparison(principal=clinician, comparison_id=row["comparison_id"])
    assert auth["disclosure_state"] == "authorized"
    assert auth["arbitration"]["clinical_truth_selected"] is False


def test_source_change_flags_reconsideration(svc: EvidenceArbitrationService) -> None:
    _register_fixture_batch(svc)
    svc.run_arbitration(
        tenant_id="tenant-a", patient_id=SYNTHETIC_PATIENT, batch_id=SYNTHETIC_BATCH_ID
    )
    outputs, keys, _ = build_synthetic_radiology_amendment_batch(tenant_id="tenant-a")
    flagged = svc.mark_reconsideration_for_source(
        tenant_id="tenant-a", source_revision_key=keys[0], reason="late_amendment"
    )
    assert flagged >= 1


def test_independent_agreement_when_sources_align() -> None:
    loc_a = EvidenceLocator(
        source_id="feed-a",
        source_revision_key="rev-a",
        resource_type="Observation",
        resource_id="o1",
        path="Observation/o1",
    )
    loc_b = EvidenceLocator(
        source_id="feed-b",
        source_revision_key="rev-b",
        resource_type="Observation",
        resource_id="o2",
        path="Observation/o2",
    )
    claims = [
        StructuredClaim(
            claim_id="a",
            claim_type=MedxStructuredClaimType.MEASUREMENT_QUANTITY,
            subject="hba1c",
            producer_id="p1",
            producer_version="1",
            locator=loc_a,
            assertion_text="7.1%",
            observed_value={"value": 7.1, "unit": "%"},
        ),
        StructuredClaim(
            claim_id="b",
            claim_type=MedxStructuredClaimType.MEASUREMENT_QUANTITY,
            subject="hba1c",
            producer_id="p2",
            producer_version="1",
            locator=loc_b,
            assertion_text="7.1%",
            observed_value={"value": 7.1, "unit": "%"},
        ),
    ]
    cands = arbitrate_batch(
        batch_id="b",
        claims=claims,
        checkpoint="cp",
        snapshot_revision_keys={"rev-a", "rev-b"},
    )
    assert len(cands) == 1
    assert cands[0].relationship == ClaimRelationship.AGREEMENT
