"""Append-only MEDX case event types — each mutation is auditable for historical replay."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Mapping


class MedxEventType(str, Enum):
    CASE_OPENED = "case_opened"
    EVIDENCE_REVISION = "evidence_revision"
    EVIDENCE_VERSION_SELECTED = "evidence_version_selected"
    FINDING_REVISION = "finding_revision"
    RECONCILIATION_DECISION = "reconciliation_decision"
    RECONCILIATION_REVERSAL = "reconciliation_reversal"
    IMPACT_EVENT = "impact_event"
    CLINICIAN_REVIEW = "clinician_review"
    TASK_TRANSITION = "task_transition"
    OWNERSHIP_TRANSFER = "ownership_transfer"
    RULE_VERSION_PINNED = "rule_version_pinned"
    OBSERVATION_RECORDED = "observation_recorded"
    CHECKPOINT_MARKED = "checkpoint_marked"
    WORKFLOW_POLICY_CHANGE = "workflow_policy_change"


def normalize_event_type(event_type: MedxEventType | str) -> MedxEventType:
    if isinstance(event_type, MedxEventType):
        return event_type
    return MedxEventType(str(event_type))


def validate_event_payload(event_type: MedxEventType | str, payload: Mapping[str, Any]) -> None:
    """Fail closed on malformed persisted events — corrupt audit trails cannot replay safely."""
    et = normalize_event_type(event_type)
    if et == MedxEventType.CASE_OPENED:
        if not str(payload.get("case_id") or "").strip():
            raise ValueError("case_opened requires case_id")
    elif et == MedxEventType.EVIDENCE_REVISION:
        for key in ("evidence_id", "revision_id", "passage"):
            if not str(payload.get(key) or "").strip():
                raise ValueError(f"evidence_revision requires {key}")
    elif et == MedxEventType.EVIDENCE_VERSION_SELECTED:
        for key in ("evidence_id", "revision_id"):
            if not str(payload.get(key) or "").strip():
                raise ValueError(f"evidence_version_selected requires {key}")
    elif et == MedxEventType.FINDING_REVISION:
        for key in ("finding_id", "revision_id", "statement"):
            if not str(payload.get(key) or "").strip():
                raise ValueError(f"finding_revision requires {key}")
    elif et == MedxEventType.RECONCILIATION_DECISION:
        if not str(payload.get("decision_id") or "").strip():
            raise ValueError("reconciliation_decision requires decision_id")
    elif et == MedxEventType.IMPACT_EVENT:
        if not str(payload.get("impact_id") or "").strip():
            raise ValueError("impact_event requires impact_id")
    elif et == MedxEventType.CLINICIAN_REVIEW:
        if not str(payload.get("review_id") or "").strip():
            raise ValueError("clinician_review requires review_id")


def event_summary(event_type: MedxEventType | str, payload: Mapping[str, Any]) -> str:
    et = normalize_event_type(event_type)
    if et == MedxEventType.EVIDENCE_REVISION:
        return f"Evidence {payload.get('evidence_id')} revision {payload.get('revision_id')}"
    if et == MedxEventType.FINDING_REVISION:
        return f"Finding {payload.get('finding_id')} revision {payload.get('revision_id')}"
    if et == MedxEventType.CLINICIAN_REVIEW:
        return f"Clinician review {payload.get('review_id')}"
    if et == MedxEventType.TASK_TRANSITION:
        return f"Task -> {payload.get('status')}"
    return et.value