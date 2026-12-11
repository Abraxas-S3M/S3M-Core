"""Pydantic models for synthetic DDIL offline-first sync (MX-29)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, Field

from src.medical.crypto.models import SyncBundleHeader


class SyncPriorityClass(str, Enum):
    """Bandwidth scheduling — critical clinical alerts egress first under DDIL."""

    CRITICAL = "critical"
    HIGH = "high"
    ROUTINE = "routine"
    BULK = "bulk"

    def sort_key(self) -> int:
        return {
            SyncPriorityClass.CRITICAL: 0,
            SyncPriorityClass.HIGH: 1,
            SyncPriorityClass.ROUTINE: 2,
            SyncPriorityClass.BULK: 3,
        }[self]


class SyncRecordKind(str, Enum):
    """Clinical facts are append-only; deletes are explicit tombstones."""

    CLINICAL_FACT = "clinical_fact"
    OPERATIONAL = "operational"


class VectorClock(BaseModel):
    entries: Dict[str, int] = Field(default_factory=dict)

    def as_dict(self) -> Dict[str, int]:
        return dict(self.entries)


class SyncRecord(BaseModel):
    record_id: str = Field(..., min_length=1, max_length=128)
    kind: SyncRecordKind
    domain: str = Field(..., min_length=1, max_length=64)
    patient_ref: str = Field(default="synthetic", max_length=128)
    payload: Dict[str, Any] = Field(default_factory=dict)
    vector_clock: VectorClock = Field(default_factory=VectorClock)
    origin_node_id: str = Field(..., min_length=1, max_length=64)
    priority_class: SyncPriorityClass = SyncPriorityClass.ROUTINE
    is_tombstone: bool = False
    tombstone_reason: str = Field(default="", max_length=512)
    recorded_at: str = Field(..., min_length=10, max_length=40)

class SyncBundleManifest(BaseModel):
    """Signed manifest — payload is sealed inside MX-28 CryptoEnvelope."""

    bundle_id: str = Field(..., min_length=8, max_length=64)
    origin_node_id: str = Field(..., min_length=1, max_length=64)
    issued_at: str = Field(..., min_length=10, max_length=40)
    records: List[SyncRecord] = Field(default_factory=list)
    draft_notice: str = Field(default="DRAFT — clinician review required")


class SignedSyncPayload(BaseModel):
    """Inner bundle bytes: manifest plus detached Ed25519 signature."""

    manifest: SyncBundleManifest
    manifest_signature: bytes
    signer_key_id: str

    model_config = {"arbitrary_types_allowed": True}


class SealedSyncBundle(BaseModel):
    """Wire format: header references envelope; signature verified before apply."""

    header: SyncBundleHeader
    signer_key_id: str
    manifest_signature: bytes

    model_config = {"arbitrary_types_allowed": True}


class ReconciliationTaskStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"


class ReconciliationTask(BaseModel):
    task_id: str
    record_id: str
    local_clock: VectorClock
    remote_clock: VectorClock
    local_payload_digest: str
    remote_payload_digest: str
    status: ReconciliationTaskStatus = ReconciliationTaskStatus.OPEN
    created_at: str
    draft_notice: str = Field(default="DRAFT — clinician review required")


class TransferChunk(BaseModel):
    session_id: str
    bundle_id: str
    chunk_index: int = Field(ge=0)
    chunk_total: int = Field(ge=1)
    payload_b64: str
    priority_class: SyncPriorityClass


class TransferSessionState(BaseModel):
    session_id: str
    bundle_id: str
    chunk_total: int
    received_indexes: List[int] = Field(default_factory=list)
    complete: bool = False


class ApplyBundleResult(BaseModel):
    bundle_id: str
    applied: bool
    duplicate: bool = False
    records_merged: int = 0
    reconciliation_tasks_created: int = 0
    draft_notice: str = Field(default="DRAFT — clinician review required")


class ExportBundleRequest(BaseModel):
    node_id: str = Field(..., min_length=1, max_length=64)
    patient_ref: str = Field(default="synthetic", max_length=128)
    limit: int = Field(default=100, ge=1, le=500)


class DdilSyncHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="ddil_sync")
    edge_mode: bool = Field(default=True)
    draft_notice: str = Field(default="DRAFT — clinician review required")


class EdgeProfileResponse(BaseModel):
    profile: Dict[str, str]
    draft_notice: str = Field(default="DRAFT — clinician review required")
