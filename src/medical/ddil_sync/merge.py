"""Partition-tolerant record merge and reconciliation task creation (MX-29)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Tuple

from src.medical.ddil_sync.bundle import payload_digest
from src.medical.ddil_sync.models import (
    ReconciliationTask,
    ReconciliationTaskStatus,
    SyncRecord,
    SyncRecordKind,
)
from src.medical.ddil_sync.store import DdilSyncStore
from src.medical.ddil_sync.vector_clock import ClockRelation, compare, merge


def merge_remote_record(
    store: DdilSyncStore,
    remote: SyncRecord,
) -> Tuple[bool, ReconciliationTask | None]:
    """Apply one remote record. Returns (stored, optional reconciliation task)."""
    local = store.get_record(remote.record_id)
    if local is None:
        store.upsert_record(remote, enqueue=False)
        return True, None

    if remote.is_tombstone:
        merged_clock = merge(local.vector_clock.as_dict(), remote.vector_clock.as_dict())
        tomb = remote.model_copy(
            update={"vector_clock": type(remote.vector_clock)(entries=merged_clock)}
        )
        store.upsert_record(tomb, enqueue=False)
        return True, None

    relation = compare(local.vector_clock.as_dict(), remote.vector_clock.as_dict())
    if relation in (ClockRelation.BEFORE, ClockRelation.EQUAL):
        return False, None
    if relation == ClockRelation.AFTER:
        store.upsert_record(remote, enqueue=False)
        return True, None

    if local.kind == SyncRecordKind.CLINICAL_FACT or remote.kind == SyncRecordKind.CLINICAL_FACT:
        task = ReconciliationTask(
            task_id=store.new_task_id(),
            record_id=remote.record_id,
            local_clock=local.vector_clock,
            remote_clock=remote.vector_clock,
            local_payload_digest=payload_digest(local.payload),
            remote_payload_digest=payload_digest(remote.payload),
            status=ReconciliationTaskStatus.OPEN,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        store.save_reconciliation_task(task)
        return False, task

    merged_clock = merge(local.vector_clock.as_dict(), remote.vector_clock.as_dict())
    winner = remote if remote.recorded_at >= local.recorded_at else local
    store.upsert_record(
        winner.model_copy(update={"vector_clock": type(winner.vector_clock)(entries=merged_clock)}),
        enqueue=False,
    )
    return True, None


def apply_manifest_records(
    store: DdilSyncStore,
    records: List[SyncRecord],
) -> Tuple[int, int]:
    merged = 0
    tasks = 0
    for rec in records:
        stored, task = merge_remote_record(store, rec)
        if stored:
            merged += 1
        if task is not None:
            tasks += 1
    return merged, tasks
