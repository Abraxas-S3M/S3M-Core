"""Load and validate the versioned silent pilot protocol document."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Mapping

import yaml

from src.medical.silent_pilot.constants import PROTOCOL_PATH


def load_protocol(path: Path = PROTOCOL_PATH) -> Dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("protocol must be a mapping")
    required = (
        "protocol_id",
        "protocol_version",
        "intended_use",
        "site_scope",
        "inclusion_rules",
        "exclusion_rules",
        "evidence_cutoff",
        "unit_of_analysis",
        "reference_review_process",
        "metrics",
        "stop_conditions",
        "agenda_awaiting_hospital_owner",
    )
    # Hospital silent pilot must not run without explicit contract fields.
    missing = [k for k in required if k not in raw]
    if missing:
        raise ValueError(f"protocol missing keys: {missing}")
    thresholds = raw.get("acceptance_thresholds") or {}
    if thresholds.get("status") != "pending_hospital_approval":
        raise ValueError("acceptance_thresholds.status must be pending_hospital_approval for engineering runs")
    return raw


def protocol_summary(protocol: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "protocol_id": protocol.get("protocol_id"),
        "protocol_version": protocol.get("protocol_version"),
        "workflow_first": protocol.get("workflow_first"),
        "acceptance_thresholds_status": (protocol.get("acceptance_thresholds") or {}).get("status"),
        "agenda_count": len(protocol.get("agenda_awaiting_hospital_owner") or []),
    }