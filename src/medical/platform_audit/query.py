"""Query and verify the hash-chained platform audit log (MX-55)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.platform_audit.summaries import build_audit_summary, extract_refs

_LOCK = threading.RLock()
_MAX_PAGE = 200
_MAX_CHAIN_VERIFY = 500


def _audit_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_PLATFORM_AUDIT_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/platform")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "audit_chain.db")


@contextmanager
def _connect(path: str):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _encode_cursor(after_seq: int) -> str:
    raw = json.dumps({"after_seq": after_seq}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> int:
    if not cursor:
        return 0
    pad = "=" * (-len(cursor) % 4)
    raw = json.loads(base64.urlsafe_b64decode(cursor + pad).decode())
    return int(raw.get("after_seq") or 0)


def _recompute_hash(
    *,
    prev_hash: str,
    domain: str,
    event: str,
    recorded_at: str,
    payload_json: str,
) -> str:
    return hashlib.sha256(f"{prev_hash}|{domain}|{event}|{recorded_at}|{payload_json}".encode()).hexdigest()


@dataclass(frozen=True)
class ChainStatus:
    verified: bool
    verified_through_seq: int
    break_at_seq: Optional[int]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "verified": self.verified,
            "verified_through_seq": self.verified_through_seq,
            "break_at_seq": self.break_at_seq,
        }


class PlatformAuditQueryService:
    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path or _audit_db_path()

    def verify_chain(
        self,
        *,
        from_seq: int = 1,
        through_seq: int | None = None,
        max_rows: int = _MAX_CHAIN_VERIFY,
    ) -> ChainStatus:
        with _LOCK:
            with _connect(self._db_path) as conn:
                upper = through_seq if through_seq is not None else 10**12
                rows = conn.execute(
                    """
                    SELECT seq, domain, event, payload_json, recorded_at, prev_hash, entry_hash
                    FROM platform_audit
                    WHERE seq >= ? AND seq <= ?
                    ORDER BY seq ASC
                    LIMIT ?
                    """,
                    (max(1, from_seq), upper, max_rows),
                ).fetchall()
        if not rows:
            return ChainStatus(verified=True, verified_through_seq=0, break_at_seq=None)

        if int(rows[0]["seq"]) > from_seq:
            return ChainStatus(verified=False, verified_through_seq=from_seq - 1, break_at_seq=int(rows[0]["seq"]))

        expected_prev = "0" * 64
        if from_seq > 1:
            with _LOCK:
                with _connect(self._db_path) as conn:
                    prior = conn.execute(
                        "SELECT entry_hash FROM platform_audit WHERE seq = ?", (from_seq - 1,)
                    ).fetchone()
            if prior:
                expected_prev = str(prior["entry_hash"])

        verified_through = from_seq - 1
        for row in rows:
            seq = int(row["seq"])
            if str(row["prev_hash"]) != expected_prev:
                return ChainStatus(verified=False, verified_through_seq=verified_through, break_at_seq=seq)
            body = str(row["payload_json"])
            expected_hash = _recompute_hash(
                prev_hash=expected_prev,
                domain=str(row["domain"]),
                event=str(row["event"]),
                recorded_at=str(row["recorded_at"]),
                payload_json=body,
            )
            if expected_hash != str(row["entry_hash"]):
                return ChainStatus(verified=False, verified_through_seq=verified_through, break_at_seq=seq)
            expected_prev = str(row["entry_hash"])
            verified_through = seq
        return ChainStatus(verified=True, verified_through_seq=verified_through, break_at_seq=None)

    def query_events(
        self,
        *,
        domain: str | None = None,
        event: str | None = None,
        actor_id: str | None = None,
        patient_ref: str | None = None,
        from_iso: str | None = None,
        to_iso: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        page_size = min(max(1, limit), _MAX_PAGE)
        after_seq = _decode_cursor(cursor or "")

        clauses = ["seq > ?"]
        params: List[Any] = [after_seq]

        if domain:
            clauses.append("domain = ?")
            params.append(domain.strip())
        if event:
            clauses.append("event = ?")
            params.append(event.strip())
        if from_iso:
            clauses.append("recorded_at >= ?")
            params.append(from_iso.strip())
        if to_iso:
            clauses.append("recorded_at <= ?")
            params.append(to_iso.strip())

        sql = f"""
            SELECT seq, domain, event, payload_json, recorded_at, prev_hash, entry_hash
            FROM platform_audit
            WHERE {' AND '.join(clauses)}
            ORDER BY seq ASC
            LIMIT ?
        """
        params.append(page_size + 1)

        with _LOCK:
            with _connect(self._db_path) as conn:
                rows = conn.execute(sql, params).fetchall()

        has_more = len(rows) > page_size
        page_rows = rows[:page_size]
        items: List[Dict[str, Any]] = []
        last_seq = after_seq
        for row in page_rows:
            payload = str(row["payload_json"])
            payload_obj = json.loads(payload) if payload else {}
            if not isinstance(payload_obj, dict):
                payload_obj = {}
            row_actor, row_patient = extract_refs(payload_obj)
            if actor_id and (row_actor or "") != actor_id.strip():
                continue
            if patient_ref and (row_patient or "") != patient_ref.strip():
                continue
            seq = int(row["seq"])
            last_seq = seq
            items.append(
                {
                    "seq": seq,
                    "recorded_at": str(row["recorded_at"]),
                    "domain": str(row["domain"]),
                    "event": str(row["event"]),
                    "actor_id": row_actor,
                    "patient_ref": row_patient,
                    "summary": build_audit_summary(str(row["domain"]), str(row["event"]), payload),
                    "entry_hash": str(row["entry_hash"]),
                    "prev_hash": str(row["prev_hash"]),
                }
            )

        chain = self.verify_chain(from_seq=after_seq + 1 if after_seq else 1, through_seq=last_seq or None)
        next_cursor = _encode_cursor(last_seq) if has_more and last_seq else None

        return {
            "items": items,
            "next_cursor": next_cursor,
            "chain": chain.as_dict(),
        }


@lru_cache(maxsize=1)
def get_platform_audit_query_service() -> PlatformAuditQueryService:
    return PlatformAuditQueryService()


def reset_platform_audit_query_cache() -> None:
    get_platform_audit_query_service.cache_clear()
