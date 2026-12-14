"""PHI-scrubbed audit summaries from allow-listed payload fields only (MX-55)."""

from __future__ import annotations

import json
from typing import Any, Dict, FrozenSet, Mapping, Tuple

from src.medical.security_events.phi_patterns import scrub_phi_surface

# Safe fields that may appear in operator-facing summaries (never raw clinical narrative).
_GLOBAL_ALLOW: FrozenSet[str] = frozenset(
    {
        "activity",
        "case",
        "category",
        "channels",
        "control_count",
        "critical",
        "event",
        "framework",
        "notification_id",
        "pack_id",
        "purpose",
        "query_length",
        "recipient",
        "reminder_kind",
        "result_count",
        "rule_id",
        "success",
        "template_key",
        "tenant_id",
    }
)

_DOMAIN_EVENT_ALLOW: Dict[Tuple[str, str], FrozenSet[str]] = {
    ("notification", "scheduled"): frozenset({"notification_id", "tenant_id", "template_key"}),
    ("reminders", "reminder_rule_scheduled"): frozenset(
        {"rule_id", "patient_id", "reminder_kind", "channels", "critical"}
    ),
    ("audit", "events_queried"): frozenset(
        {"actor_id", "filter_domain", "filter_event", "result_count", "chain_verified"}
    ),
    ("compliance", "evidence_listed"): frozenset({"control_count"}),
    ("compliance", "evidence_pack_requested"): frozenset({"framework", "pack_id"}),
    ("console", "patient_search"): frozenset({"query_length", "result_count"}),
}


def _allowed_keys(domain: str, event: str) -> FrozenSet[str]:
    specific = _DOMAIN_EVENT_ALLOW.get((domain, event))
    if specific:
        return _GLOBAL_ALLOW | specific
    return _GLOBAL_ALLOW


def _parse_payload(payload_json: str) -> Dict[str, Any]:
    try:
        raw = json.loads(payload_json)
    except (json.JSONDecodeError, TypeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def extract_refs(payload: Mapping[str, Any]) -> tuple[str | None, str | None]:
    actor = payload.get("actor_id") or payload.get("granted_by") or payload.get("recipient")
    patient = payload.get("patient_ref") or payload.get("patient_id") or payload.get("subject_id")
    actor_id = str(actor).strip() if actor else None
    patient_ref = str(patient).strip() if patient else None
    return actor_id, patient_ref


def build_audit_summary(domain: str, event: str, payload_json: str) -> str:
    """Build a one-line scrubbed summary; never includes disallowed payload keys."""
    payload = _parse_payload(payload_json)
    allowed = _allowed_keys(domain, event)
    parts: list[str] = [f"{domain}:{event}"]
    for key in sorted(allowed):
        if key not in payload:
            continue
        value = payload[key]
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            text = scrub_phi_surface(json.dumps(value, sort_keys=True, default=str))
        else:
            text = scrub_phi_surface(str(value))
        parts.append(f"{key}={text}")
    return scrub_phi_surface(" ".join(parts))
