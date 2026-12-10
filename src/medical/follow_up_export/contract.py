"""Recorded receiver contract and verification artifacts for operator rehearsal."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.follow_up_export.destination import ExportDestination, load_export_policy


def receiver_contract_record(destination: ExportDestination) -> Dict[str, Any]:
    policy = load_export_policy()
    return {
        "policy_version": policy.get("policy_version"),
        "contract_id": destination.receiver_contract_id,
        "destination_id": destination.destination_id,
        "export_format": destination.export_format,
        "allowed_fields": sorted(destination.allowed_fields),
        "excluded_content_categories": sorted(destination.excluded_content_categories),
        "max_body_bytes": destination.max_body_bytes,
        "transport_semantics": {
            "transport_accepted": "Hospital ACK of HTTP/post body only",
            "apply_confirmed": "Receiver attests summary applied to chart (separate poll)",
        },
    }


def verification_result(
    *,
    scenario: str,
    passed: bool,
    delivery_state: str,
    transport_outcome: str,
    apply_outcome: str,
    exported_fields: List[str],
    detail: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "scenario": scenario,
        "passed": passed,
        "delivery_state": delivery_state,
        "transport_outcome": transport_outcome,
        "apply_outcome": apply_outcome,
        "exported_fields": sorted(exported_fields),
        "detail": detail,
    }