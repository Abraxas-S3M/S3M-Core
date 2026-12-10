"""Entity cardinality probes — detect duplicate obligations, referrals, or patient messages."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional


def _count_table(db_path: str, sql: str) -> int:
    if not db_path or db_path == ":memory:":
        return 0
    path = Path(db_path)
    if not path.is_file():
        return 0
    conn = sqlite3.connect(path)
    try:
        try:
            row = conn.execute(sql).fetchone()
            return int(row[0]) if row else 0
        except sqlite3.OperationalError:
            return 0
    finally:
        conn.close()


def snapshot_entity_counts(
    *,
    follow_up_db: str,
    handoff_db: str,
    patient_id: str,
) -> Dict[str, Any]:
    obligations = _count_table(
        follow_up_db,
        f"SELECT COUNT(*) FROM obligations WHERE patient_id='{patient_id}'",
    )
    handoffs = _count_table(
        handoff_db,
        f"SELECT COUNT(*) FROM clinician_handoff WHERE patient_id='{patient_id}'",
    )
    messages = _count_table(
        follow_up_db,
        "SELECT COUNT(*) FROM pc_information_requests",
    )
    responses = _count_table(
        follow_up_db,
        "SELECT COUNT(*) FROM pc_patient_responses",
    )
    return {
        "obligations": obligations,
        "referral_handoffs": handoffs,
        "information_requests": messages,
        "patient_responses": responses,
    }


def assert_no_duplicate_growth(
    baseline: Dict[str, Any],
    after_recovery: Dict[str, Any],
    *,
    expected_obligations: int = 1,
    expected_handoffs: Optional[int] = None,
) -> Dict[str, Any]:
    """After interrupted-import recovery + idempotent replay, obligations/referrals must not fork."""
    handoff_expect = (
        expected_handoffs
        if expected_handoffs is not None
        else int(baseline.get("referral_handoffs", 1))
    )
    ok = (
        after_recovery.get("obligations", 0) == expected_obligations
        and after_recovery.get("referral_handoffs", 0) == handoff_expect
        and after_recovery.get("obligations", 0) <= int(baseline.get("obligations", 1))
        and after_recovery.get("referral_handoffs", 0) <= handoff_expect
    )
    return {
        "ok": ok,
        "baseline": baseline,
        "after_recovery": after_recovery,
        "expected_obligations": expected_obligations,
        "expected_handoffs": handoff_expect,
        "messages_unchanged": {
            "baseline_requests": baseline.get("information_requests"),
            "after_requests": after_recovery.get("information_requests"),
        },
    }