"""Trusted evidence snapshots — authorized ids map to durable revision fences."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

from src.medical.persistence.store import MedxPersistenceStore
from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass(frozen=True)
class TrustedEvidenceSnapshot:
    snapshot_id: str
    tenant_id: str
    patient_id: str
    modalities: frozenset[str]
    source_revision_keys: tuple[str, ...]
    payload: Dict[str, Any]
    revoked: bool = False

    @property
    def source_ids(self) -> Set[str]:
        ids: Set[str] = set()
        for key in self.source_revision_keys:
            parts = key.split(":")
            if len(parts) >= 2:
                ids.add(parts[1])
        explicit = self.payload.get("source_ids") or []
        for sid in explicit:
            if str(sid).strip():
                ids.add(str(sid).strip())
        return ids

    def to_authorized_dict(self) -> Dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "modalities": sorted(self.modalities),
            "source_revision_keys": list(self.source_revision_keys),
            "payload": dict(self.payload),
            "revoked": self.revoked,
            "synthetic_only": bool(self.payload.get("synthetic_only", True)),
        }


class SnapshotAccessError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def resolve_trusted_snapshot(
    store: MedxPersistenceStore,
    *,
    snapshot_id: str,
    tenant_id: str,
    patient_id: str,
    principal: Optional[MedxWorkflowPrincipal] = None,
) -> TrustedEvidenceSnapshot:
    row = store.get_evidence_snapshot(snapshot_id=snapshot_id)
    if row is None:
        raise SnapshotAccessError("unknown_snapshot", f"snapshot not found: {snapshot_id}")
    if row["tenant_id"] != tenant_id:
        raise SnapshotAccessError("tenant_mismatch", "snapshot tenant does not match request")
    if row["patient_id"] != patient_id:
        raise SnapshotAccessError("patient_mismatch", "snapshot patient does not match request")
    if row.get("revoked_at"):
        raise SnapshotAccessError("revoked_snapshot", "snapshot access revoked before retrieval")

    snap_body = row["snapshot"]
    modalities = frozenset(str(m) for m in (snap_body.get("modalities") or []) if str(m).strip())
    rev_keys = tuple(str(k) for k in (snap_body.get("source_revision_keys") or []) if str(k).strip())
    trusted = TrustedEvidenceSnapshot(
        snapshot_id=snapshot_id,
        tenant_id=tenant_id,
        patient_id=patient_id,
        modalities=modalities,
        source_revision_keys=rev_keys,
        payload=dict(snap_body.get("payload") or snap_body),
        revoked=False,
    )
    if principal is not None:
        for source_id in trusted.source_ids:
            if not principal.allows_source(source_id):
                raise SnapshotAccessError(
                    "source_grant_denied",
                    f"principal lacks grant for source {source_id}",
                )
    return trusted


def snapshot_has_modalities(snapshot: TrustedEvidenceSnapshot, required: List[str]) -> bool:
    return set(required).issubset(set(snapshot.modalities))