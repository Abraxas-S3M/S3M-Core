"""Operational scorecard derived from persisted case events and rehearsal inputs."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from src.medical.case.service import get_medx_case_store
from src.medical.synthetic_case.constants import DEMO06_CASE_ID
from src.medical.service_line_pilot.constants import PROMPT_SCOPE


def build_operational_scorecard(
    *,
    connected: Dict[str, Any],
    simulation_inputs: Dict[str, Any],
    package_verification: Dict[str, Any],
) -> Dict[str, Any]:
    store = get_medx_case_store()
    events = store.fetch_events_as_of_current(DEMO06_CASE_ID)
    event_rows: List[Dict[str, Any]] = [
        {
            "type": getattr(e.event_type, "value", str(e.event_type)),
            "txn_serial": e.txn_serial,
            "payload_keys": sorted((e.payload or {}).keys()),
        }
        for e in events
    ]
    metrics = {
        "case_events_total": len(event_rows),
        "obligation_reopened": connected.get("obligation_reopened"),
        "referral_handoff_id": connected.get("referral_handoff_id"),
        "patient_response_recorded": connected.get("patient_response_recorded"),
        "task_closed_with_evidence": connected.get("task_closed_with_evidence"),
        "package_verified": package_verification.get("ok"),
        "site_profile_count": len(package_verification.get("site_profiles") or []),
    }
    linkage = [
        {
            "metric": "obligation_reopened",
            "simulation_input": "demo06_amended.envelope.json",
            "fixture_digest": (simulation_inputs.get("fixture_digests") or {}).get("amended"),
        },
        {
            "metric": "referral_handoff_id",
            "simulation_input": "site_alpha_contract_v1 → site_beta_contract_v1",
            "fixture_digest": (simulation_inputs.get("fixture_digests") or {}).get("site_alpha"),
        },
        {
            "metric": "patient_response_recorded",
            "simulation_input": f"patient_locale={connected.get('patient_locale')}",
            "fixture_digest": None,
        },
    ]
    return {
        "scorecard_schema": "medx.service_line_operational_scorecard.v1",
        "prompt_coverage": PROMPT_SCOPE,
        "metrics": metrics,
        "simulation_input_linkage": linkage,
        "persisted_events": event_rows,
        "engineering_note": (
            "Scorecard measures synthetic rehearsal fidelity only; not clinical outcomes."
        ),
    }


def write_operational_scorecard(path, body: Dict[str, Any]) -> Dict[str, Any]:
    path.write_text(json.dumps(body, indent=2, sort_keys=True), encoding="utf-8")
    return body