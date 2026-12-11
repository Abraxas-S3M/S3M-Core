"""MEDX specialist task router — routing, audit decisions, and producer validation."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.task_router.execution import get_model_execution_gate
from src.medical.task_router.models import MedxSpecialistTaskRequest, RouteOutcome, default_policy_version
from src.medical.task_router.router import MedxTaskRouter
from src.medical.task_router.service import register_trusted_snapshot, route_specialist_task
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def medx_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx_router.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    clear_medx_store_singleton()
    get_model_execution_gate().reset()
    yield db
    clear_medx_store_singleton()


@pytest.fixture
def store(medx_db: Path) -> MedxPersistenceStore:
    return MedxPersistenceStore(medx_db)


@pytest.fixture
def principal() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="clin-router",
        tenant_id="tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"patient-*"}),
        source_grants=frozenset({"medplum", "feed-hospital-lab-a", "feed-hospital-lab-b", "synthea"}),
        auth_source="test",
    )


@pytest.fixture
def router(store: MedxPersistenceStore) -> MedxTaskRouter:
    return MedxTaskRouter(store=store)


def _register_amended_snapshot(store: MedxPersistenceStore, snapshot_id: str = "snap-amended-1") -> str:
    register_trusted_snapshot(
        store,
        snapshot_id=snapshot_id,
        tenant_id="tenant-a",
        patient_id="patient-demo-06",
        modalities=["fhir_diagnostic_report"],
        source_revision_keys=["tenant-a:medplum:rev-amended:abc123456789"],
        source_ids=["medplum"],
        payload={"amended_impression": "SYNTHETIC amended nodule impression for review."},
    )
    return snapshot_id


def _base_request(**kwargs: object) -> MedxSpecialistTaskRequest:
    defaults = {
        "task_id": "summarize_amended_report",
        "purpose": "clinician_review_queue",
        "authorized_snapshot_id": "snap-amended-1",
        "available_modalities": frozenset({"fhir_diagnostic_report"}),
        "policy_version": default_policy_version(),
        "tenant_id": "tenant-a",
        "patient_id": "patient-demo-06",
    }
    defaults.update(kwargs)
    return MedxSpecialistTaskRequest(**defaults)  # type: ignore[arg-type]


def test_completed_route_with_audit_decision(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    result = router.route(_base_request())
    assert result["outcome"] == RouteOutcome.COMPLETED
    assert result["proposal_id"]
    assert result["decision"]["selection"] == "s3m.det.summarize_amended_report"
    assert result["decision"]["policy_version"] == default_policy_version()
    assert result["decision"]["eligible_producers"]
    audit = router.get_run_audit(run_id=result["run_id"])
    assert audit and len(audit["decisions"]) >= 1


def test_explicit_abstention_missing_checkpoint_params(
    store: MedxPersistenceStore, router: MedxTaskRouter
) -> None:
    register_trusted_snapshot(
        store,
        snapshot_id="snap-cp-pair",
        tenant_id="tenant-a",
        patient_id="case-replay-demo",
        modalities=["review_checkpoint_pair"],
        source_revision_keys=[],
    )
    req = _base_request(
        task_id="summarize_checkpoint_delta",
        purpose="audit_trail",
        authorized_snapshot_id="snap-cp-pair",
        available_modalities=frozenset({"review_checkpoint_pair"}),
        patient_id="case-replay-demo",
        task_params={},
    )
    result = router.route(req)
    assert result["outcome"] == RouteOutcome.ABSTAINED
    assert "missing_checkpoint_pair" in result["detail"]


def test_missing_request_modality(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    req = _base_request(available_modalities=frozenset({"wrong_modality"}))
    result = router.route(req)
    assert result["outcome"] == RouteOutcome.POLICY_DENIED
    assert result["detail"] == "missing_request_modality"


def test_invalid_purpose(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    req = _base_request(purpose="autonomous_treatment")
    result = router.route(req)
    assert result["outcome"] == RouteOutcome.POLICY_DENIED
    assert result["detail"] == "invalid_purpose"


def test_missing_source_grant(store: MedxPersistenceStore, router: MedxTaskRouter, principal: MedxWorkflowPrincipal) -> None:
    _register_amended_snapshot(store)
    denied = MedxWorkflowPrincipal(
        actor_id="clin",
        tenant_id="tenant-a",
        capabilities=principal.capabilities,
        patient_grants=principal.patient_grants,
        source_grants=frozenset({"ohif"}),
        auth_source="test",
    )
    result = router.route(_base_request(), principal=denied)
    assert result["outcome"] == RouteOutcome.POLICY_DENIED
    assert "source_grant_denied" in result["detail"]


def test_revoked_snapshot_before_retrieval(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    snap = _register_amended_snapshot(store)
    assert store.revoke_evidence_snapshot(snapshot_id=snap)
    result = router.route(_base_request())
    assert result["outcome"] == RouteOutcome.INSUFFICIENT_EVIDENCE
    assert "revoked_snapshot" in result["detail"]


def test_repeated_request_is_idempotent(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    first = router.route(_base_request())
    second = router.route(_base_request())
    assert first["run_id"] == second["run_id"]
    assert second.get("idempotent_replay") is True


def test_new_snapshot_creates_new_run(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store, "snap-amended-1")
    first = router.route(_base_request())
    _register_amended_snapshot(store, "snap-amended-2")
    second = router.route(_base_request(authorized_snapshot_id="snap-amended-2"))
    assert first["run_id"] != second["run_id"]
    assert router.get_run_audit(run_id=first["run_id"])
    assert router.get_run_audit(run_id=second["run_id"])


def test_timeout_and_fallback(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    result = router.route(_base_request(), force_primary_timeout=True)
    assert result["outcome"] in {RouteOutcome.PARTIAL_RESULTS, RouteOutcome.COMPLETED}
    assert result["decision"].get("fallback_outcome") == "primary_timeout"
    assert result["decision"]["selection"] == "s3m.det.summarize_amended_report_fallback"


def test_blocked_model_zero_execution_calls(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    gate = get_model_execution_gate()
    gate.reset()
    result = router.route(
        _base_request(preferred_producer_id="s3m.fixture.model_blocked_probe"),
    )
    assert result["outcome"] == RouteOutcome.INADMISSIBLE_PRODUCER
    assert gate.call_count == 0


def test_invalid_producer_output(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    result = router.route(
        _base_request(preferred_producer_id="s3m.fixture.invalid_producer_output"),
    )
    assert result["outcome"] == RouteOutcome.INVALID_RESPONSE
    assert result.get("validation_results")


def test_competing_workers_same_run(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    req = _base_request()
    results: list[str] = []

    def worker() -> None:
        out = router.route(req)
        results.append(out["run_id"])

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(results)) == 1


def test_identify_discrepancy_task(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    register_trusted_snapshot(
        store,
        snapshot_id="snap-pet-dual",
        tenant_id="tenant-a",
        patient_id="urn:medx:internal:patient:ambiguous-002",
        modalities=["pet_dual_feed"],
        source_revision_keys=[
            "tenant-a:feed-hospital-lab-a:v1:aaaaaaaaaaaa",
            "tenant-a:feed-hospital-lab-b:v1:bbbbbbbbbbbb",
        ],
        source_ids=["feed-hospital-lab-a", "feed-hospital-lab-b"],
    )
    req = _base_request(
        task_id="identify_structured_source_discrepancy",
        purpose="reconciliation_review",
        authorized_snapshot_id="snap-pet-dual",
        available_modalities=frozenset({"pet_dual_feed"}),
        patient_id="urn:medx:internal:patient:ambiguous-002",
    )
    result = router.route(req)
    assert result["outcome"] == RouteOutcome.COMPLETED
    assert "creatinine mismatch" in result["contract"]["candidate_findings"][0]["summary"].lower()


def test_checkpoint_delta_task(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    register_trusted_snapshot(
        store,
        snapshot_id="snap-checkpoints",
        tenant_id="tenant-a",
        patient_id="case-replay-demo",
        modalities=["review_checkpoint_pair"],
        source_revision_keys=[],
    )
    req = _base_request(
        task_id="summarize_checkpoint_delta",
        purpose="audit_trail",
        authorized_snapshot_id="snap-checkpoints",
        available_modalities=frozenset({"review_checkpoint_pair"}),
        patient_id="case-replay-demo",
        task_params={
            "from_checkpoint_label": "before_first_review",
            "to_checkpoint_label": "after_first_review",
        },
    )
    result = router.route(req)
    assert result["outcome"] == RouteOutcome.COMPLETED
    assert "Checkpoint delta" in result["contract"]["candidate_findings"][0]["summary"]


def test_route_via_service_principal(
    store: MedxPersistenceStore, principal: MedxWorkflowPrincipal
) -> None:
    _register_amended_snapshot(store)
    out = route_specialist_task(
        principal=principal,
        task_id="summarize_amended_report",
        purpose="clinician_review_queue",
        authorized_snapshot_id="snap-amended-1",
        patient_id="patient-demo-06",
        available_modalities=["fhir_diagnostic_report"],
        store=store,
    )
    assert out["outcome"] == RouteOutcome.COMPLETED


def test_cancellation_before_execution(store: MedxPersistenceStore, router: MedxTaskRouter) -> None:
    _register_amended_snapshot(store)
    result = router.route(_base_request(cancel=True))
    assert result["outcome"] == RouteOutcome.CANCELLED


def test_insufficient_evidence_modality_on_snapshot(
    store: MedxPersistenceStore, router: MedxTaskRouter
) -> None:
    register_trusted_snapshot(
        store,
        snapshot_id="snap-wrong-mod",
        tenant_id="tenant-a",
        patient_id="patient-demo-06",
        modalities=["fhir_bundle_only"],
        source_revision_keys=["tenant-a:medplum:rev:abc123456789"],
        source_ids=["medplum"],
    )
    result = router.route(_base_request(authorized_snapshot_id="snap-wrong-mod"))
    assert result["outcome"] == RouteOutcome.INSUFFICIENT_EVIDENCE
<<<<<<< HEAD


def test_deterministic_imaging_followup_producer_dispatch() -> None:
    from src.medical.config import load_task_router_config
    from src.medical.task_router.producers import dispatch_deterministic_producer
    from src.medical.task_router.registry import MedxProducerRegistry
    from src.medical.task_router.snapshots import TrustedEvidenceSnapshot

    registry = MedxProducerRegistry(load_task_router_config())
    registration = registry.get("s3m.det.extract_imaging_followup_recommendation")
    assert registration is not None
    snapshot = TrustedEvidenceSnapshot(
        snapshot_id="snap-followup",
        tenant_id="tenant-a",
        patient_id="patient-syn",
        modalities=frozenset({"fhir_diagnostic_report_text"}),
        source_revision_keys=("tenant-a:medplum:rev1:abc",),
        payload={
            "report_text": (
                "8 mm nodule in right upper lobe. Follow-up CT in 3 months per Fleischner."
            ),
        },
    )
    contract = dispatch_deterministic_producer(
        registration,
        snapshot=snapshot,
        purpose="clinician_review_queue",
        task_id="extract_imaging_followup_recommendation",
    )
    assert contract.bounded_task == "extract_imaging_followup_recommendation"
    assert contract.candidate_findings
    assert "DRAFT" in contract.candidate_findings[0].summary
=======
>>>>>>> a5deff2f (feat(medx): repo hygiene and parallel-agent scaffolding (MX-03))
