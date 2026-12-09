"""MEDX synthetic checkpoint — persistence, ingestion convergence, and producer contract."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import pytest

from src.medical.admission import evaluate_model_admission
from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract
from src.medical.ingestion.pipeline import ingest_fhir_delivery, replay_historical_snapshot
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION, run_migrations
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton, revision_key
from src.medical.redaction import redact_finding_for_brief, redact_text_surface
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.checkpoint_service import (
    close_task,
    findings_brief,
    reopen_task_after_invalidated_closure,
    run_deterministic_producer_fixture,
    submit_producer_contract,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def medx_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    clear_medx_store_singleton()
    yield db
    clear_medx_store_singleton()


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


def _ingest(store: MedxPersistenceStore, *, tenant: str, delivery_id: str, seed: int, rev: str, seq: int):
    bundle = generate_synthetic_bundle(seed).bundle
    return ingest_fhir_delivery(
        store,
        tenant_id=tenant,
        source_id="synthea",
        delivery_id=delivery_id,
        opaque_revision=rev,
        bundle=bundle,
        revision_seq=seq,
    )


def test_fresh_database_schema(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    assert store.schema_version() == CURRENT_SCHEMA_VERSION
    store.close()


def test_migration_preserves_v1_delivery(medx_db: Path) -> None:
    conn = sqlite3.connect(str(medx_db))
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL);")
    conn.execute("INSERT INTO schema_version(version) VALUES (1);")
    conn.execute(
        """
        CREATE TABLE deliveries (
            tenant_id TEXT NOT NULL,
            delivery_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            opaque_revision TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            bundle_json TEXT NOT NULL,
            received_at TEXT NOT NULL,
            status TEXT NOT NULL,
            PRIMARY KEY (tenant_id, delivery_id)
        );
        """
    )
    conn.execute(
        """
        INSERT INTO deliveries VALUES (
            'tenant-a','d-v1','synthea','rev-old','abc','{}','2024-01-01T00:00:00+00:00','accepted'
        );
        """
    )
    conn.commit()
    conn.close()

    store = MedxPersistenceStore(medx_db)
    row = store.get_delivery(tenant_id="tenant-a", delivery_id="d-v1")
    assert row is not None
    assert row.status == "accepted"
    assert store.schema_version() == CURRENT_SCHEMA_VERSION
    store.close()


def test_duplicate_and_reordered_deliveries(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    first = _ingest(store, tenant="tenant-a", delivery_id="d1", seed=7, rev="r2", seq=2)
    dup = _ingest(store, tenant="tenant-a", delivery_id="d1", seed=7, rev="r2", seq=2)
    assert first.status == "accepted"
    assert dup.status == "duplicate"

    late = _ingest(store, tenant="tenant-a", delivery_id="d2", seed=8, rev="r1", seq=1)
    assert late.status == "pending_revision_order"
    head = store.get_source_head(tenant_id="tenant-a", source_id="synthea")
    assert head is not None
    assert head["opaque_revision"] == "r2"
    store.close()


def test_competing_opaque_revision_rejected(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    a = _ingest(store, tenant="tenant-a", delivery_id="c1", seed=3, rev="same", seq=1)
    assert a.status == "accepted"
    bundle_b = generate_synthetic_bundle(99).bundle
    result = ingest_fhir_delivery(
        store,
        tenant_id="tenant-a",
        source_id="synthea",
        delivery_id="c2",
        opaque_revision="same",
        bundle=bundle_b,
        revision_seq=2,
    )
    assert result.status == "rejected"
    store.close()


def test_reference_map_pending_explicit(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    bundle = generate_synthetic_bundle(1).bundle
    pending = ingest_fhir_delivery(
        store,
        tenant_id="tenant-a",
        source_id="synthea",
        delivery_id="p1",
        opaque_revision="r1",
        bundle=bundle,
        reference_map_resolved=False,
    )
    assert pending.status == "pending_reference_map"
    assert pending.pending_reason == "reference_mapping_unresolved"
    store.close()


def test_independent_event_order_converges(tmp_path: Path) -> None:
    def run_ordered(db: Path, order: tuple[tuple[str, int, str], ...]) -> int:
        store = MedxPersistenceStore(db)
        for delivery, seed, rev in order:
            _ingest(store, tenant="tenant-a", delivery_id=delivery, seed=seed, rev=rev, seq=1)
        count = store.logical_open_task_count(tenant_id="tenant-a")
        store.close()
        return count

    db1 = tmp_path / "order_a.db"
    db2 = tmp_path / "order_b.db"
    count_a = run_ordered(db1, (("o-a", 10, "rev-a"), ("o-b", 11, "rev-b")))
    count_b = run_ordered(db2, (("o-b", 11, "rev-b"), ("o-a", 10, "rev-a")))
    assert count_a == count_b == 2


def test_identical_external_id_different_tenants(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    _ingest(store, tenant="tenant-a", delivery_id="t1", seed=4, rev="ra", seq=1)
    _ingest(store, tenant="tenant-b", delivery_id="t2", seed=4, rev="ra", seq=1)
    brief_a = findings_brief(principal=clinician, store=store)
    clinician_b = MedxWorkflowPrincipal(
        actor_id="clin-1",
        tenant_id="tenant-b",
        capabilities=clinician.capabilities,
        patient_grants=clinician.patient_grants,
        source_grants=clinician.source_grants,
        auth_source="test",
    )
    brief_b = findings_brief(principal=clinician_b, store=store)
    assert brief_a["findings"] and brief_b["findings"]
    assert brief_a["findings"][0]["external_id"] == brief_b["findings"][0]["external_id"]
    store.close()


def test_restricted_evidence_redacted_from_brief(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    with store.transaction() as conn:
        store.upsert_finding(
            conn,
            tenant_id="tenant-a",
            patient_id="synthetic-x",
            source_revision_key="rev",
            external_id="RESTRICTED-ABC",
            display_summary="hidden",
            restricted=True,
            producer_id=None,
            payload={"classification": "restricted"},
        )
    brief = findings_brief(principal=clinician, store=store)
    assert all("RESTRICTED" not in json.dumps(brief) for _ in [0])
    assert redact_text_surface("log RESTRICTED-ABC tail") == "log [REDACTED] tail"
    assert redact_finding_for_brief({"restricted": True, "display_summary": "x"}) is None
    store.close()


def test_task_close_reopen_and_reviews(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    ing = _ingest(store, tenant="tenant-a", delivery_id="task1", seed=5, rev="rt", seq=1)
    assert ing.source_revision_key
    tasks = store.list_open_tasks(tenant_id="tenant-a")
    task_id = tasks[0]["task_id"]
    close_task(
        principal=clinician,
        store=store,
        task_id=task_id,
        closure_revision_key=ing.source_revision_key,
    )
    reopen_task_after_invalidated_closure(
        principal=clinician,
        store=store,
        task_id=task_id,
        reason="closure_evidence_invalidated",
    )
    reviews = store.list_reviews(task_id=task_id)
    assert reviews and reviews[-1]["verdict"] == "reopen"
    store.close()


def test_producer_fixture_and_quarantined_model_blocked(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    result = run_deterministic_producer_fixture(principal=clinician, store=store, seed=42)
    assert result["model_execution_blocked"] is True
    assert result["findings_materialized"] >= 1
    verdict = evaluate_model_admission("medgemma_2_e4b")
    assert verdict.admitted
    assert verdict.inference_allowed is False
    store.close()


def test_historical_replay_learned_ordering(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    ingest_fhir_delivery(
        store,
        tenant_id="tenant-a",
        source_id="synthea",
        delivery_id="h1",
        opaque_revision="h-rev-1",
        bundle=generate_synthetic_bundle(1).bundle,
        revision_seq=1,
        learned_at="2024-02-01T00:00:00+00:00",
    )
    ingest_fhir_delivery(
        store,
        tenant_id="tenant-a",
        source_id="synthea",
        delivery_id="h2",
        opaque_revision="h-rev-2",
        bundle=generate_synthetic_bundle(2).bundle,
        revision_seq=2,
        learned_at="2024-03-01T00:00:00+00:00",
    )
    timeline = replay_historical_snapshot(store, tenant_id="tenant-a")
    assert [t["opaque_revision"] for t in timeline] == ["h-rev-1", "h-rev-2"]
    store.close()


def test_database_reopen_after_restart(medx_db: Path) -> None:
    store = MedxPersistenceStore(medx_db)
    _ingest(store, tenant="tenant-a", delivery_id="restart", seed=6, rev="rs", seq=1)
    store.close()
    clear_medx_store_singleton()
    store2 = MedxPersistenceStore(medx_db)
    assert store2.get_delivery(tenant_id="tenant-a", delivery_id="restart") is not None
    store2.close()


def test_concurrent_ingest_with_separate_connections(medx_db: Path) -> None:
    barrier = threading.Barrier(2)

    def worker(delivery_id: str, seed: int) -> str:
        store = MedxPersistenceStore(medx_db)
        barrier.wait()
        result = _ingest(store, tenant="tenant-a", delivery_id=delivery_id, seed=seed, rev=f"rev-{delivery_id}", seq=1)
        store.close()
        return result.status

    statuses = []
    threads = [
        threading.Thread(target=lambda: statuses.append(worker("cc1", 20))),
        threading.Thread(target=lambda: statuses.append(worker("cc2", 21))),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert "accepted" in statuses
    store = MedxPersistenceStore(medx_db)
    assert store.logical_open_task_count(tenant_id="tenant-a") >= 1
    store.close()


def test_finding_traces_to_source_revision(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    ing = _ingest(store, tenant="tenant-a", delivery_id="trace1", seed=12, rev="tr", seq=1)
    brief = findings_brief(principal=clinician, store=store)
    assert ing.source_revision_key
    assert brief["findings"][0]["source_revision_key"] == ing.source_revision_key
    store.close()


def test_contract_validation_via_submit(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    contract = build_deterministic_producer_contract(tenant_id="tenant-a", seed=42)
    out = submit_producer_contract(principal=clinician, store=store, contract_body=contract.to_dict())
    assert any(v["check"] == "model_inference_allowed" for v in out["validation_results"])
    store.close()