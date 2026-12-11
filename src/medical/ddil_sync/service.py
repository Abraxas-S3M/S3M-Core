"""DDIL offline-first sync orchestration (MX-29)."""

from __future__ import annotations

import os
import threading
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List

from src.medical.crypto.key_management import MedxCryptoKeyRing, synthetic_key_id
from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.ddil_sync.bundle import open_bundle, seal_bundle
from src.medical.ddil_sync.edge import edge_deployment_profile
from src.medical.ddil_sync.merge import apply_manifest_records
from src.medical.ddil_sync.models import (
    ApplyBundleResult,
    DdilSyncHealthResponse,
    EdgeProfileResponse,
    SealedSyncBundle,
    SyncPriorityClass,
    SyncRecord,
    SyncRecordKind,
    TransferChunk,
    TransferSessionState,
)
from src.medical.ddil_sync.store import DdilSyncStore
from src.medical.ddil_sync.transfer import assemble_bundle_bytes, chunk_bundle, ingest_chunk
from src.medical.ddil_sync.vector_clock import increment
from src.medical.platform_hooks import append_audit, require_consent, t

_SERVICE_LOCK = threading.RLock()


class DdilSyncService:
    def __init__(
        self,
        *,
        store: DdilSyncStore | None = None,
        key_ring: MedxCryptoKeyRing | None = None,
        node_id: str | None = None,
    ) -> None:
        db = store or DdilSyncStore(
            db_path=os.environ.get("S3M_MEDX_DDIL_SYNC_DB", ":memory:")
        )
        self._store = db
        self._node_id = node_id or os.environ.get("S3M_MEDX_DDIL_NODE_ID", "edge-synthetic-1")
        if key_ring is None:
            self._key_ring = _default_key_ring()
        else:
            self._key_ring = key_ring
        self._kem_id = getattr(self._key_ring, "_test_kem_id", None) or synthetic_key_id("ddil-kem")
        self._sig_id = getattr(self._key_ring, "_test_sig_id", None) or synthetic_key_id("ddil-sig")
        self._chunk_buckets: dict[str, dict[int, bytes]] = {}

    @require_consent(category="clinical", purpose="care_coordination")
    def health(self, *, principal, patient_ref: str = "synthetic") -> DdilSyncHealthResponse:  # noqa: ANN001
        append_audit("ddil_sync", "health_check", {"patient_ref": patient_ref})
        _ = t("ddil_sync.health.banner", locale="en")
        return DdilSyncHealthResponse(edge_mode=True)

    def edge_profile(self) -> EdgeProfileResponse:
        return EdgeProfileResponse(profile=edge_deployment_profile())

    @require_consent(category="clinical", purpose="care_coordination")
    def append_clinical_fact(
        self,
        *,
        principal,  # noqa: ANN001
        patient_ref: str,
        fact: Dict[str, Any],
        priority: SyncPriorityClass = SyncPriorityClass.ROUTINE,
    ) -> SyncRecord:
        from src.medical.ddil_sync.models import VectorClock

        record_id = f"fact-{uuid.uuid4().hex[:12]}"
        clock = increment({}, self._node_id)
        record = SyncRecord(
            record_id=record_id,
            kind=SyncRecordKind.CLINICAL_FACT,
            domain="ddil_sync",
            patient_ref=patient_ref,
            payload=fact,
            vector_clock=VectorClock(entries=clock),
            origin_node_id=self._node_id,
            priority_class=priority,
            recorded_at=datetime.now(timezone.utc).isoformat(),
        )
        self._store.upsert_record(record)
        append_audit(
            "ddil_sync",
            "clinical_fact_appended",
            {"record_id": record_id, "patient_ref": patient_ref},
        )
        return record

    @require_consent(category="clinical", purpose="care_coordination")
    def export_bundle(
        self, *, principal, patient_ref: str = "synthetic", limit: int = 100  # noqa: ANN001
    ) -> SealedSyncBundle:
        records = self._store.list_outbox(limit=limit)
        sealed = seal_bundle(
            origin_node_id=self._node_id,
            records=records,
            kem_key_id=self._kem_id,
            signer_key_id=self._sig_id,
            key_ring=self._key_ring,
        )
        self._store.clear_outbox_ids([r.record_id for r in records])
        append_audit(
            "ddil_sync",
            "bundle_exported",
            {"bundle_id": sealed.header.bundle_id, "record_count": len(records)},
        )
        return sealed

    @require_consent(category="clinical", purpose="care_coordination")
    def apply_bundle(
        self, sealed: SealedSyncBundle, *, principal, patient_ref: str = "synthetic"  # noqa: ANN001
    ) -> ApplyBundleResult:
        bundle_id = sealed.header.bundle_id
        if self._store.is_bundle_applied(bundle_id):
            return ApplyBundleResult(bundle_id=bundle_id, applied=False, duplicate=True)

        manifest, _sig = open_bundle(sealed, key_ring=self._key_ring)
        first_apply = self._store.mark_bundle_applied(bundle_id)
        if not first_apply:
            return ApplyBundleResult(bundle_id=bundle_id, applied=False, duplicate=True)

        merged, tasks = apply_manifest_records(self._store, manifest.records)
        append_audit(
            "ddil_sync",
            "bundle_applied",
            {
                "bundle_id": bundle_id,
                "records_merged": merged,
                "reconciliation_tasks": tasks,
            },
        )
        return ApplyBundleResult(
            bundle_id=bundle_id,
            applied=True,
            records_merged=merged,
            reconciliation_tasks_created=tasks,
        )

    def begin_chunked_export(
        self,
        sealed: SealedSyncBundle,
        *,
        priority: SyncPriorityClass,
    ) -> tuple[str, List[TransferChunk]]:
        session_id, chunks = chunk_bundle(sealed, priority_class=priority)
        state = TransferSessionState(
            session_id=session_id,
            bundle_id=sealed.header.bundle_id,
            chunk_total=chunks[0].chunk_total if chunks else 1,
            complete=True,
        )
        self._store.save_transfer_session(state)
        return session_id, chunks

    def receive_chunk(self, chunk: TransferChunk) -> TransferSessionState:
        state = self._store.get_transfer_session(chunk.session_id)
        bucket = self._chunk_buckets.setdefault(chunk.session_id, {})
        updated = ingest_chunk(state, chunk, bucket)
        self._store.save_transfer_session(updated)
        return updated

    def complete_chunked_import(self, session_id: str) -> SealedSyncBundle:
        state = self._store.get_transfer_session(session_id)
        if state is None:
            raise ValueError("unknown transfer session")
        bucket = self._chunk_buckets.get(session_id, {})
        raw = assemble_bundle_bytes(state, bucket)
        from src.medical.ddil_sync.transfer import deserialize_sealed_bundle

        sealed = deserialize_sealed_bundle(raw)
        return sealed

    def list_reconciliation_tasks(self) -> List[dict]:
        return [t.model_dump(mode="json") for t in self._store.list_open_reconciliation_tasks()]


def _default_key_ring() -> MedxCryptoKeyRing:
    provider = ClassicalCryptoProvider()
    ring = MedxCryptoKeyRing()
    kem_id = synthetic_key_id("ddil-kem")
    sig_id = synthetic_key_id("ddil-sig")
    ring.register_kem(provider.generate_kem_keypair(kem_id))
    ring.register_signing(provider.generate_signing_keypair(sig_id))
    ring._test_kem_id = kem_id  # type: ignore[attr-defined]
    ring._test_sig_id = sig_id  # type: ignore[attr-defined]
    return ring


@lru_cache(maxsize=1)
def get_ddil_sync_service() -> DdilSyncService:
    with _SERVICE_LOCK:
        return DdilSyncService()
