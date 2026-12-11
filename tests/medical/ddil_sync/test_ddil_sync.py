from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_ddil_sync_routes import router
from src.medical.crypto.errors import MedxCryptoIntegrityError
from src.medical.ddil_sync.bundle import open_bundle
from src.medical.ddil_sync.models import (
    SyncPriorityClass,
    SyncRecord,
    SyncRecordKind,
    VectorClock,
)
from src.medical.ddil_sync.service import DdilSyncService
from src.medical.ddil_sync.store import DdilSyncStore
from src.medical.ddil_sync.transfer import assemble_bundle_bytes, chunk_bundle, ingest_chunk


def test_partition_merge_bidirectional(
    ddil_principal, ddil_node_a: DdilSyncService, ddil_node_b: DdilSyncService
) -> None:
    principal = ddil_principal
    ddil_node_a.append_clinical_fact(
        principal=principal, patient_ref="synthetic", fact={"note": "alpha-observation"}
    )
    ddil_node_b.append_clinical_fact(
        principal=principal, patient_ref="synthetic", fact={"note": "bravo-observation"}
    )
    bundle_a = ddil_node_a.export_bundle(principal=principal, patient_ref="synthetic")
    bundle_b = ddil_node_b.export_bundle(principal=principal, patient_ref="synthetic")
    res_ab = ddil_node_b.apply_bundle(bundle_a, principal=principal, patient_ref="synthetic")
    res_ba = ddil_node_a.apply_bundle(bundle_b, principal=principal, patient_ref="synthetic")
    assert res_ab.applied and res_ba.applied
    assert res_ab.records_merged == 1 and res_ba.records_merged == 1


def test_tampered_bundle_rejected(
    ddil_principal, ddil_node_a: DdilSyncService, ddil_node_b: DdilSyncService
) -> None:
    principal = ddil_principal
    ddil_node_a.append_clinical_fact(principal=principal, patient_ref="synthetic", fact={"v": 1})
    sealed = ddil_node_a.export_bundle(principal=principal, patient_ref="synthetic")
    tampered = copy.deepcopy(sealed)
    tampered.header.envelope.ciphertext = tampered.header.envelope.ciphertext[:-1] + bytes(
        [tampered.header.envelope.ciphertext[-1] ^ 0x01]
    )
    with pytest.raises(MedxCryptoIntegrityError):
        ddil_node_b.apply_bundle(tampered, principal=principal, patient_ref="synthetic")


def test_conflict_creates_reconciliation_task(
    ddil_principal, ddil_key_ring, ddil_node_a: DdilSyncService
) -> None:
    from src.medical.ddil_sync.bundle import seal_bundle

    record_id = "fact-shared-id"
    now = datetime.now(timezone.utc).isoformat()
    local = SyncRecord(
        record_id=record_id,
        kind=SyncRecordKind.CLINICAL_FACT,
        domain="ddil_sync",
        payload={"value": "local"},
        vector_clock=VectorClock(entries={"node-alpha": 1}),
        origin_node_id="node-alpha",
        recorded_at=now,
    )
    remote = SyncRecord(
        record_id=record_id,
        kind=SyncRecordKind.CLINICAL_FACT,
        domain="ddil_sync",
        payload={"value": "remote"},
        vector_clock=VectorClock(entries={"node-bravo": 1}),
        origin_node_id="node-bravo",
        recorded_at=now,
    )
    ddil_node_a._store.upsert_record(local, enqueue=False)
    sealed = seal_bundle(
        origin_node_id="node-bravo",
        records=[remote],
        kem_key_id=ddil_key_ring._test_kem_id,  # type: ignore[attr-defined]
        signer_key_id=ddil_key_ring._test_sig_id,  # type: ignore[attr-defined]
        key_ring=ddil_key_ring,
    )
    result = ddil_node_a.apply_bundle(sealed, principal=ddil_principal, patient_ref="synthetic")
    assert result.reconciliation_tasks_created == 1
    tasks = ddil_node_a.list_reconciliation_tasks()
    assert len(tasks) == 1
    assert tasks[0]["record_id"] == record_id


def test_replay_idempotent(
    ddil_principal, ddil_node_a: DdilSyncService, ddil_node_b: DdilSyncService
) -> None:
    principal = ddil_principal
    ddil_node_a.append_clinical_fact(principal=principal, patient_ref="synthetic", fact={"seq": 1})
    sealed = ddil_node_a.export_bundle(principal=principal, patient_ref="synthetic")
    first = ddil_node_b.apply_bundle(sealed, principal=principal, patient_ref="synthetic")
    second = ddil_node_b.apply_bundle(sealed, principal=principal, patient_ref="synthetic")
    assert first.applied and first.duplicate is False
    assert second.applied is False and second.duplicate is True


def test_outbox_priority_ordering(ddil_key_ring) -> None:
    store = DdilSyncStore(":memory:")
    now = datetime.now(timezone.utc).isoformat()
    for idx, pri in enumerate(
        (
            SyncPriorityClass.BULK,
            SyncPriorityClass.CRITICAL,
            SyncPriorityClass.ROUTINE,
        )
    ):
        store.upsert_record(
            SyncRecord(
                record_id=f"r{idx}",
                kind=SyncRecordKind.OPERATIONAL,
                domain="ddil_sync",
                payload={"i": idx},
                vector_clock=VectorClock(entries={"n": 1}),
                origin_node_id="n",
                priority_class=pri,
                recorded_at=now,
            )
        )
    ordered = store.list_outbox(limit=10)
    assert [r.priority_class for r in ordered] == [
        SyncPriorityClass.CRITICAL,
        SyncPriorityClass.ROUTINE,
        SyncPriorityClass.BULK,
    ]


def test_chunked_transfer_round_trip(ddil_principal, ddil_node_a: DdilSyncService) -> None:
    principal = ddil_principal
    ddil_node_a.append_clinical_fact(principal=principal, patient_ref="synthetic", fact={"chunk": True})
    sealed = ddil_node_a.export_bundle(principal=principal, patient_ref="synthetic")
    _session_id, chunks = chunk_bundle(sealed, max_chunk_bytes=128)
    state = None
    bucket: dict[int, bytes] = {}
    for chunk in chunks:
        state = ingest_chunk(state, chunk, bucket)
    assert state is not None and state.complete
    raw = assemble_bundle_bytes(state, bucket)
    import json

    from src.medical.ddil_sync.transfer import deserialize_sealed_bundle

    reopened = deserialize_sealed_bundle(raw)
    manifest, _ = open_bundle(reopened, key_ring=ddil_node_a._key_ring)
    assert len(manifest.records) == 1


def test_api_health_smoke(ddil_consent_db, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "1")
    from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
    from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get(
        "/api/medical/ddil_sync/health",
        headers={
            FIXTURE_ACTOR_HEADER: "care-team-coordinator",
            FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["domain"] == "ddil_sync"
