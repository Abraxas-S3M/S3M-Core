"""Append-only hash-chained audit for every MEDX model gateway attempt (allowed or blocked)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from src.medical.model_gateway.models import DataClassification
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema

_GENESIS = "GENESIS"


@dataclass(frozen=True)
class GatewayAuditEvent:
    """One tamper-evident row — prompt text is never stored for regulated classifications."""

    audit_id: str
    request_id: str
    tenant_id: str
    provider_id: str
    model_id: str
    data_classification: str
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    cost_usd: str
    prompt_sha256: str
    prompt_text_stored: str
    decision: str
    reason: str
    recorded_at: str
    prev_hash: str
    row_hash: str


def _row_hash(payload: Dict[str, Any]) -> str:
    material = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def prompt_digest(messages: Any, data_classification: DataClassification) -> tuple[str, str]:
    """Return (sha256, stored_prompt_text) — only SYNTHETIC may persist message bodies in audit."""
    serialized = json.dumps(
        [{"role": m.role, "content": m.content} for m in messages],
        sort_keys=True,
        ensure_ascii=False,
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    stored = serialized if data_classification == DataClassification.SYNTHETIC else ""
    return digest, stored


def ensure_gateway_audit_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    migrate_schema()
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_model_gateway_audit (
            audit_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            model_id TEXT NOT NULL,
            data_classification TEXT NOT NULL,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cached_input_tokens INTEGER NOT NULL DEFAULT 0,
            cost_usd TEXT NOT NULL DEFAULT '0',
            prompt_sha256 TEXT NOT NULL,
            prompt_text_stored TEXT NOT NULL DEFAULT '',
            decision TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            recorded_at TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            row_hash TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_medx_mg_audit_request
            ON medx_model_gateway_audit(request_id, recorded_at);
        """
    )
    db.commit()


def _last_row_hash(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT row_hash FROM medx_model_gateway_audit ORDER BY recorded_at DESC, audit_id DESC LIMIT 1"
    ).fetchone()
    return str(row[0]) if row else _GENESIS


class MedxModelGatewayAuditStore:
    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn

    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            ensure_gateway_audit_schema()
            self._conn = get_medx_workflow_connection()
        else:
            ensure_gateway_audit_schema(self._conn)
        return self._conn

    def append(
        self,
        *,
        request_id: str,
        tenant_id: str,
        provider_id: str,
        model_id: str,
        data_classification: DataClassification,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_input_tokens: int = 0,
        cost_usd: Decimal = Decimal("0"),
        prompt_sha256: str,
        prompt_text_stored: str = "",
        decision: str,
        reason: str = "",
    ) -> GatewayAuditEvent:
        conn = self.connection
        prev = _last_row_hash(conn)
        recorded_at = datetime.now(timezone.utc).isoformat()
        audit_id = str(uuid.uuid4())
        base = {
            "audit_id": audit_id,
            "request_id": request_id,
            "tenant_id": tenant_id,
            "provider_id": provider_id,
            "model_id": model_id,
            "data_classification": data_classification.value,
            "input_tokens": int(input_tokens),
            "output_tokens": int(output_tokens),
            "cached_input_tokens": int(cached_input_tokens),
            "cost_usd": str(cost_usd),
            "prompt_sha256": prompt_sha256,
            "prompt_text_stored": prompt_text_stored,
            "decision": decision,
            "reason": reason,
            "recorded_at": recorded_at,
            "prev_hash": prev,
        }
        row_hash = _row_hash(base)
        conn.execute(
            """
            INSERT INTO medx_model_gateway_audit (
                audit_id, request_id, tenant_id, provider_id, model_id, data_classification,
                input_tokens, output_tokens, cached_input_tokens, cost_usd, prompt_sha256,
                prompt_text_stored, decision, reason, recorded_at, prev_hash, row_hash
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                audit_id,
                request_id,
                tenant_id,
                provider_id,
                model_id,
                data_classification.value,
                int(input_tokens),
                int(output_tokens),
                int(cached_input_tokens),
                str(cost_usd),
                prompt_sha256,
                prompt_text_stored,
                decision,
                reason,
                recorded_at,
                prev,
                row_hash,
            ),
        )
        conn.commit()
        return GatewayAuditEvent(**base, row_hash=row_hash)

    def list_for_request(self, request_id: str) -> List[GatewayAuditEvent]:
        conn = self.connection
        rows = conn.execute(
            """
            SELECT * FROM medx_model_gateway_audit WHERE request_id = ? ORDER BY recorded_at ASC
            """,
            (request_id,),
        ).fetchall()
        return [
            GatewayAuditEvent(
                audit_id=r["audit_id"],
                request_id=r["request_id"],
                tenant_id=r["tenant_id"],
                provider_id=r["provider_id"],
                model_id=r["model_id"],
                data_classification=r["data_classification"],
                input_tokens=int(r["input_tokens"]),
                output_tokens=int(r["output_tokens"]),
                cached_input_tokens=int(r["cached_input_tokens"]),
                cost_usd=str(r["cost_usd"]),
                prompt_sha256=r["prompt_sha256"],
                prompt_text_stored=r["prompt_text_stored"] or "",
                decision=r["decision"],
                reason=r["reason"] or "",
                recorded_at=r["recorded_at"],
                prev_hash=r["prev_hash"],
                row_hash=r["row_hash"],
            )
            for r in rows
        ]

    def verify_chain(self) -> Dict[str, Any]:
        conn = self.connection
        rows = conn.execute(
            "SELECT * FROM medx_model_gateway_audit ORDER BY recorded_at ASC, audit_id ASC"
        ).fetchall()
        expected_prev = _GENESIS
        errors: List[str] = []
        for r in rows:
            if r["prev_hash"] != expected_prev:
                errors.append(f"prev_hash mismatch at {r['audit_id']}")
            base = {
                "audit_id": r["audit_id"],
                "request_id": r["request_id"],
                "tenant_id": r["tenant_id"],
                "provider_id": r["provider_id"],
                "model_id": r["model_id"],
                "data_classification": r["data_classification"],
                "input_tokens": int(r["input_tokens"]),
                "output_tokens": int(r["output_tokens"]),
                "cached_input_tokens": int(r["cached_input_tokens"]),
                "cost_usd": r["cost_usd"],
                "prompt_sha256": r["prompt_sha256"],
                "prompt_text_stored": r["prompt_text_stored"] or "",
                "decision": r["decision"],
                "reason": r["reason"] or "",
                "recorded_at": r["recorded_at"],
                "prev_hash": r["prev_hash"],
            }
            if _row_hash(base) != r["row_hash"]:
                errors.append(f"row_hash mismatch at {r['audit_id']}")
            expected_prev = r["row_hash"]
        return {"valid": len(errors) == 0, "errors": errors, "entries": len(rows)}