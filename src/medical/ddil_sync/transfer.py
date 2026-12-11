"""Resumable chunked transfer with priority ordering for DDIL links (MX-29)."""

from __future__ import annotations

import base64
import json
import math
import uuid
from typing import Any, List, Tuple

from src.medical.ddil_sync.models import SealedSyncBundle, TransferChunk, TransferSessionState


def _deb64ify(node: Any) -> Any:
    if isinstance(node, dict):
        if set(node.keys()) == {"$b64"}:
            return base64.b64decode(str(node["$b64"]).encode("ascii"))
        return {str(k): _deb64ify(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_deb64ify(v) for v in node]
    return node


def _pack_bytes_fields(node: Any) -> Any:
    """Tag raw byte fields so JSON chunking stays UTF-8 safe over DDIL links."""
    if isinstance(node, bytes):
        return {"$b64": base64.b64encode(node).decode("ascii")}
    if isinstance(node, dict):
        return {str(k): _pack_bytes_fields(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_pack_bytes_fields(v) for v in node]
    return node


def _serialized_bundle_bytes(sealed: SealedSyncBundle) -> bytes:
    packed = _pack_bytes_fields(sealed.model_dump(mode="python"))
    return json.dumps(packed, sort_keys=True, separators=(",", ":")).encode("utf-8")


def deserialize_sealed_bundle(raw: bytes) -> SealedSyncBundle:
    doc = json.loads(raw.decode("utf-8"))
    restored = _deb64ify(doc)
    return SealedSyncBundle.model_validate(restored)


def chunk_bundle(
    sealed: SealedSyncBundle,
    *,
    max_chunk_bytes: int = 4096,
    priority_class=None,
) -> Tuple[str, List[TransferChunk]]:
    from src.medical.ddil_sync.models import SyncPriorityClass

    pri = priority_class or SyncPriorityClass.ROUTINE
    raw = _serialized_bundle_bytes(sealed)
    session_id = f"xfer-{uuid.uuid4().hex[:12]}"
    chunk_total = max(1, math.ceil(len(raw) / max_chunk_bytes))
    chunks: List[TransferChunk] = []
    for idx in range(chunk_total):
        start = idx * max_chunk_bytes
        piece = raw[start : start + max_chunk_bytes]
        chunks.append(
            TransferChunk(
                session_id=session_id,
                bundle_id=sealed.header.bundle_id,
                chunk_index=idx,
                chunk_total=chunk_total,
                payload_b64=base64.b64encode(piece).decode("ascii"),
                priority_class=pri,
            )
        )
    return session_id, chunks


def ingest_chunk(
    state: TransferSessionState | None,
    chunk: TransferChunk,
    bucket: dict[int, bytes],
) -> TransferSessionState:
    if state is None:
        state = TransferSessionState(
            session_id=chunk.session_id,
            bundle_id=chunk.bundle_id,
            chunk_total=chunk.chunk_total,
        )
    if chunk.session_id != state.session_id or chunk.bundle_id != state.bundle_id:
        raise ValueError("chunk session or bundle mismatch")
    if chunk.chunk_index in state.received_indexes:
        return state
    bucket[chunk.chunk_index] = base64.b64decode(chunk.payload_b64.encode("ascii"))
    new_indexes = sorted(set(state.received_indexes + [chunk.chunk_index]))
    complete = len(new_indexes) >= state.chunk_total
    return TransferSessionState(
        session_id=state.session_id,
        bundle_id=state.bundle_id,
        chunk_total=state.chunk_total,
        received_indexes=new_indexes,
        complete=complete,
    )


def assemble_bundle_bytes(state: TransferSessionState, bucket: dict[int, bytes]) -> bytes:
    if not state.complete:
        raise ValueError("transfer session incomplete")
    parts = [bucket[i] for i in range(state.chunk_total)]
    return b"".join(parts)
