"""Silent-pilot adjudication — independent rubric on frozen case without clinician prose."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List

from src.medical.hospital_acceptance.constants import SILENT_PILOT_SCHEMA
from src.medical.synthetic_case.constants import DEMO06_CHECKPOINT_LABEL, WORKFLOW_FINDING_ID


def _frozen_digest(state: Dict[str, Any]) -> str:
    subset = {
        "obligation_status": (state.get("follow_up_obligation") or {}).get("status"),
        "finding_id": state.get("workflow_finding_id"),
        "effective_impacts": state.get("effective_impact_keys"),
        "handoff_pending": state.get("handoff_pending"),
    }
    blob = json.dumps(subset, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def run_silent_pilot(
    *,
    pre_amendment_state: Dict[str, Any],
    post_amendment_state: Dict[str, Any],
    checkpoint_label: str,
    obligation_reopened: bool,
) -> Dict[str, Any]:
    """
    Independent adjudication: verify obligation reopened after amendment and
  checkpoint label matches authoritative case ledger contract.
    """
    checks: List[Dict[str, Any]] = []

    def record(check_id: str, expected: Any, observed: Any) -> None:
        checks.append(
            {
                "check_id": check_id,
                "expected": expected,
                "observed": observed,
                "passed": expected == observed,
            }
        )

    pre_ob = (pre_amendment_state.get("follow_up_obligation") or {}).get("status")
    post_ob = (post_amendment_state.get("follow_up_obligation") or {}).get("status")
    record("obligation_closed_before_amendment", "closed", pre_ob)
    record("obligation_reopened_after_amendment", "open", post_ob)
    record("amendment_reopen_flag", True, obligation_reopened)
    record("checkpoint_label", DEMO06_CHECKPOINT_LABEL, checkpoint_label)
    record("finding_stable_id", WORKFLOW_FINDING_ID, post_amendment_state.get("workflow_finding_id"))

    passed = sum(1 for c in checks if c["passed"])
    failed = len(checks) - passed
    aggregate_verdict = "agree" if failed == 0 else "disagree"

    return {
        "silent_pilot_schema": SILENT_PILOT_SCHEMA,
        "frozen_case_digest": _frozen_digest(post_amendment_state),
        "independent_adjudication": {
            "verdict": aggregate_verdict,
            "checks": checks,
            "passed": passed,
            "failed": failed,
        },
        "aggregate_results": {
            "total_checks": len(checks),
            "pass_rate": round(passed / len(checks), 4) if checks else 0.0,
        },
    }