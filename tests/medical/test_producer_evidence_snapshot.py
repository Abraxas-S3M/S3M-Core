"""Server-issued producer evidence snapshots and boundary enforcement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract, enrich_snapshot_anchors_from_bundle
from src.medical.handoff.specialist_producer import CONTRACT_VERSION_V2
from src.medical.ingestion.pipeline import ingest_fhir_delivery
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton, revision_key
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.checkpoint_service import (
    issue_producer_evidence_snapshot,
    run_deterministic_producer_fixture,
    submit_producer_contract,
)
from src.medical.handoff.evidence_snapshot import issue_evidence_snapshot
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.synthetic_seed import FINDING_ID
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.store import PatientEvidenceStore
from src.medical.workflow.repository import WorkflowRepository
from src.medical.workflow.synthetic_seed import seed_synthetic_imaging_workflow
from src.medical.pet.service import PatientEvidenceService


@pytest.fixture
def medx_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    clear_medx_store_singleton()
    yield db
    clear_medx_store_singleton()


@pytest.fixture
def profile_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "profile.db"
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(db))
    from src.medical.pet.service import get_patient_evidence_service, get_profile_store

    get_profile_store.cache_clear()
    get_patient_evidence_service.cache_clear()
    yield db
    get_profile_store.cache_clear()
    get_patient_evidence_service.cache_clear()


@pytest.fixture
def clinician(medx_db: Path) -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="clin-1",
        tenant_id="tenant-a",
        capabilities=frozenset(
            {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT, MedxCapability.IMPORT}
        ),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"synthea", "medplum"}),
        auth_source="test",
    )


def _ingest_seed(store: MedxPersistenceStore, *, seed: int = 42) -> tuple[str, str]:
    synth = generate_synthetic_bundle(seed)
    result = ingest_fhir_delivery(
        store,
        tenant_id="tenant-a",
        source_id="synthea",
        delivery_id=f"d-{seed}",
        opaque_revision=f"rev-{seed}",
        bundle=synth.bundle,
        revision_seq=1,
    )
    assert result.source_revision_key
    return synth.patient_id, result.source_revision_key


def _valid_contract(store: MedxPersistenceStore, clinician: MedxWorkflowPrincipal, seed: int = 42):
    patient_id, rev_key = _ingest_seed(store, seed=seed)
    issued = issue_evidence_snapshot(
        store,
        principal=clinician,
        patient_id=patient_id,
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        committed_revision_key=rev_key,
    )
    delivery = store.get_accepted_delivery_by_revision_key(
        tenant_id="tenant-a", source_revision_key=rev_key
    )
    assert delivery
    issued = enrich_snapshot_anchors_from_bundle(issued, bundle=delivery["bundle"])
    contract = build_deterministic_producer_contract(
        tenant_id="tenant-a", issued_snapshot=issued
    )
    return contract, issued, rev_key, patient_id


def test_valid_fixture_submission(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, issued, _, _ = _valid_contract(store, clinician)
    out = submit_producer_contract(
        principal=clinician, store=store, contract_body=contract.to_dict()
    )
    assert out["status"] == "accepted"
    assert out["findings_materialized"] == 1
    assert out["server_disposition"]["lifecycle_state"] == "draft_review"
    assert issued.snapshot_id == contract.evidence_snapshot_id
    store.close()


def test_wrong_patient_rejected(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["patient_id"] = "synthetic-wrong"
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert any("patient_mismatch" in r for r in out["rejection_reasons"])
    store.close()


def test_revoked_source_grant(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    narrowed = MedxWorkflowPrincipal(
        actor_id=clinician.actor_id,
        tenant_id=clinician.tenant_id,
        capabilities=clinician.capabilities,
        patient_grants=clinician.patient_grants,
        source_grants=frozenset({"medplum"}),
        auth_source="test",
    )
    out = submit_producer_contract(
        principal=narrowed, store=store, contract_body=contract.to_dict()
    )
    assert out["status"] == "rejected"
    assert any("source_revoked" in r for r in out["rejection_reasons"])
    store.close()


def test_stale_snapshot_after_new_head(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, rev_key, patient_id = _valid_contract(store, clinician, seed=7)
    ingest_fhir_delivery(
        store,
        tenant_id="tenant-a",
        source_id="synthea",
        delivery_id="d-new",
        opaque_revision="rev-new",
        bundle=generate_synthetic_bundle(99).bundle,
        revision_seq=2,
    )
    out = submit_producer_contract(
        principal=clinician, store=store, contract_body=contract.to_dict()
    )
    assert out["status"] == "rejected"
    assert any("snapshot_stale" in r for r in out["rejection_reasons"])
    assert rev_key and patient_id
    store.close()


def test_missing_citation(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["citation_edges"] = []
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert any("missing_citation" in r for r in out["rejection_reasons"])
    store.close()


def test_incorrect_digest_in_untrusted_anchor(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["source_anchors"][0]["content_sha256"] = "0" * 64
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert any("incorrect_digest" in r or "digest_mismatch" in r for r in out["rejection_reasons"])
    store.close()


def test_orphan_citation_edge(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["citation_edges"][0]["from_finding_external_id"] = "missing-finding"
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert any("orphan_edge" in r for r in out["rejection_reasons"])
    store.close()


def test_duplicate_submission(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    first = submit_producer_contract(
        principal=clinician, store=store, contract_body=contract.to_dict()
    )
    assert first["status"] == "accepted"
    second = submit_producer_contract(
        principal=clinician, store=store, contract_body=contract.to_dict()
    )
    assert second["status"] == "rejected"
    assert any("duplicate_submission" in r for r in second["rejection_reasons"])
    store.close()


def test_unsupported_claim_type(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["candidate_findings"][0]["claim_type"] = "treatment_directive"
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert any("unsupported_claim_type" in r for r in out["rejection_reasons"])
    store.close()


def test_blocked_model_zero_candidates(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["producer_kind"] = "model"
    body["producer_id"] = "s3m.model.medgemma"
    body["requested_model_id"] = "medgemma_2_e4b"
    body["model_run_provenance"] = {
        "run_id": "run-test-001",
        "model_id": "medgemma_2_e4b",
        "artifact_digest": "abc",
    }
    before = len(store.list_findings(tenant_id="tenant-a"))
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "accepted_no_candidates"
    assert out["findings_materialized"] == 0
    assert out["model_execution_blocked"] is True
    assert len(store.list_findings(tenant_id="tenant-a")) == before
    store.close()


def test_invalid_submission_does_not_mutate_clinician_finding_or_tasks(
    medx_db: Path, profile_db: Path, clinician: MedxWorkflowPrincipal
) -> None:
    store = MedxPersistenceStore(medx_db)
    pet_store = PatientEvidenceStore(profile_db)
    evidence = PatientEvidenceService(pet_store)
    repo = WorkflowRepository(pet_store)
    principal = MedxPrincipal(
        tenant_id="tenant-a", actor_id="clin-1", allowed_patient_ids=frozenset({"patient-demo"})
    )
    seeded = seed_synthetic_imaging_workflow(
        principal=principal,
        patient_id="patient-demo",
        evidence_service=evidence,
        workflow_repo=repo,
    )
    clinician_revision = repo.latest_finding_revision(
        tenant_id="tenant-a", finding_id=FINDING_ID
    )
    contract, _, _, _ = _valid_contract(store, clinician)
    tasks_before = store.list_open_tasks(tenant_id="tenant-a")
    bad = contract.to_dict()
    bad["patient_id"] = "synthetic-evil"
    out = submit_producer_contract(principal=clinician, store=store, contract_body=bad)
    assert out["status"] == "rejected"
    after = repo.latest_finding_revision(tenant_id="tenant-a", finding_id=FINDING_ID)
    assert after["revision_id"] == clinician_revision["revision_id"]
    assert store.list_open_tasks(tenant_id="tenant-a") == tasks_before
    assert seeded["finding"]["finding_id"] == FINDING_ID
    pet_store.close()
    store.close()


def test_run_deterministic_fixture_e2e(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    result = run_deterministic_producer_fixture(principal=clinician, store=store, seed=42)
    assert result["status"] == "accepted"
    assert result["findings_materialized"] >= 1
    assert result["evidence_snapshot_id"]
    store.close()


def test_issue_snapshot_api_shape(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    patient_id, rev_key = _ingest_seed(store)
    payload = issue_producer_evidence_snapshot(
        principal=clinician,
        store=store,
        patient_id=patient_id,
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        committed_revision_key=rev_key,
    )
    assert payload["snapshot_version"] == "s3m.medx.evidence_snapshot.v1"
    assert payload["policy_version"]
    assert payload["anchors"] and payload["anchors"][0]["anchor_id"]
    store.close()


def test_v1_contract_cannot_materialize(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["contract_version"] = "s3m.medx.specialist_producer.v1"
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert out["findings_materialized"] == 0
    store.close()


def test_client_validation_results_not_trusted(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract, _, _, _ = _valid_contract(store, clinician)
    body = contract.to_dict()
    body["validation_results"] = [{"check": "fake", "passed": True, "detail": "forged"}]
    body["patient_id"] = "synthetic-wrong"
    out = submit_producer_contract(principal=clinician, store=store, contract_body=body)
    assert out["status"] == "rejected"
    assert not any(v["check"] == "fake" and v["passed"] for v in out["validation_results"])
    store.close()