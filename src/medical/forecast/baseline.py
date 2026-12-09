"""Personal baseline service — deterministic longitudinal anchor from fenced PET evidence."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.forecast.constants import DEFAULT_POLICY_VERSION, HBA1C_LOINC
from src.medical.pet.canonical import semantic_digest
from src.medical.pet.store import PatientEvidenceStore


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_hba1c(payload_json: str) -> Optional[float]:
    try:
        payload = json.loads(payload_json)
    except json.JSONDecodeError:
        return None
    if str(payload.get("loinc") or "") != HBA1C_LOINC:
        return None
    qty = payload.get("quantity") or {}
    val = qty.get("value")
    if val is None:
        return None
    return float(val)


def compute_personal_baseline(
    store: PatientEvidenceStore,
    *,
    tenant_id: str,
    patient_id: str,
    evidence_checkpoint_commit_seq: int,
    policy_version: str = DEFAULT_POLICY_VERSION,
    persist: bool = True,
) -> Dict[str, Any]:
    """
    Mean HbA1c-like synthetic observation values visible at or before the checkpoint.
    Look-ahead prevention: revisions with commit_seq > checkpoint are excluded.
    """
    conn = store.connection
    rows = conn.execute(
        """
        SELECT sr.revision_id, sr.binding_id, sr.payload_json, sr.commit_seq
        FROM source_revisions sr
        JOIN source_bindings sb ON sb.binding_id = sr.binding_id
        WHERE sb.tenant_id=? AND sb.patient_id=? AND sr.commit_seq <= ?
        ORDER BY sr.commit_seq ASC;
        """,
        (tenant_id, patient_id, evidence_checkpoint_commit_seq),
    ).fetchall()
    values: List[float] = []
    revision_ids: List[str] = []
    for row in rows:
        v = _parse_hba1c(str(row["payload_json"]))
        if v is not None:
            values.append(v)
            revision_ids.append(str(row["revision_id"]))
    if not values:
        baseline_value = None
    else:
        baseline_value = sum(values) / len(values)
    baseline_body = {
        "metric": HBA1C_LOINC,
        "value": baseline_value,
        "sample_count": len(values),
        "source_revision_ids": revision_ids,
        "evidence_checkpoint_commit_seq": evidence_checkpoint_commit_seq,
    }
    baseline_id = f"bl-{uuid.uuid4().hex[:24]}"
    if persist:
        conn.execute(
            """
            INSERT INTO medx_personal_baselines
            (baseline_id, tenant_id, patient_id, evidence_checkpoint_commit_seq,
             baseline_json, computed_at, policy_version)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                baseline_id,
                tenant_id,
                patient_id,
                evidence_checkpoint_commit_seq,
                json.dumps(baseline_body, ensure_ascii=True, sort_keys=True),
                _utc_now(),
                policy_version,
            ),
        )
        conn.commit()
    return {
        "baseline_id": baseline_id,
        "policy_version": policy_version,
        "digest": semantic_digest(baseline_body),
        **baseline_body,
    }