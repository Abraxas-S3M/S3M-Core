"""Fold persisted MEDX events into a checkpoint-fenced chart projection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.medical.case.events import MedxEventType
from src.medical.case.impact import MedxImpactEvent
from src.medical.case.store import MedxPersistedEvent


@dataclass
class EvidenceState:
    evidence_id: str
    revisions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    selected_revision_id: Optional[str] = None

    def visible_passage(self) -> Optional[Dict[str, Any]]:
        if not self.selected_revision_id:
            return None
        rev = self.revisions.get(self.selected_revision_id)
        if not rev:
            return None
        return {
            "evidence_id": self.evidence_id,
            "revision_id": self.selected_revision_id,
            "passage": rev.get("passage"),
            "source_id": rev.get("source_id"),
            "recorded_txn_serial": rev.get("recorded_txn_serial"),
        }


@dataclass
class FindingState:
    finding_id: str
    revisions: List[Dict[str, Any]] = field(default_factory=list)
    active_revision_id: Optional[str] = None

    def active_statement(self) -> Optional[Dict[str, Any]]:
        for rev in reversed(self.revisions):
            if rev.get("revision_id") == self.active_revision_id and not rev.get("superseded"):
                return rev
        return None


@dataclass
class CaseProjection:
    case_id: str
    txn_serial_fence: int
    rule_versions: Dict[str, str] = field(default_factory=dict)
    evidence: Dict[str, EvidenceState] = field(default_factory=dict)
    findings: Dict[str, FindingState] = field(default_factory=dict)
    reconciliations: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    impacts: List[MedxImpactEvent] = field(default_factory=list)
    reviews: List[Dict[str, Any]] = field(default_factory=list)
    observations: List[Dict[str, Any]] = field(default_factory=list)
    task_status: str = "open"
    accountable_owner: str = ""
    workflow_policy: Dict[str, Any] = field(default_factory=dict)
    event_index_by_id: Dict[str, MedxPersistedEvent] = field(default_factory=dict)

    def timeline(self) -> List[Dict[str, Any]]:
        """Chart placement by clinical event time; only entities known at fence."""
        items: List[Tuple[str, str, Dict[str, Any]]] = []
        for obs in self.observations:
            items.append(
                (
                    str(obs.get("clinical_event_time") or ""),
                    str(obs.get("recorded_txn_serial") or ""),
                    {
                        "kind": "observation",
                        "clinical_event_time": obs.get("clinical_event_time"),
                        "label": obs.get("label"),
                        "observation_id": obs.get("observation_id"),
                        "available_at_txn_serial": obs.get("recorded_txn_serial"),
                    },
                )
            )
        for ev in self.evidence.values():
            passage = ev.visible_passage()
            if passage:
                rev = ev.revisions.get(ev.selected_revision_id or "")
                items.append(
                    (
                        str((rev or {}).get("clinical_event_time") or ""),
                        str(passage.get("recorded_txn_serial") or ""),
                        {
                            "kind": "evidence",
                            "clinical_event_time": (rev or {}).get("clinical_event_time"),
                            "evidence_id": ev.evidence_id,
                            "revision_id": passage.get("revision_id"),
                            "available_at_txn_serial": passage.get("recorded_txn_serial"),
                        },
                    )
                )
        for finding in self.findings.values():
            active = finding.active_statement()
            if active:
                items.append(
                    (
                        str(active.get("clinical_event_time") or ""),
                        str(active.get("recorded_txn_serial") or ""),
                        {
                            "kind": "finding",
                            "clinical_event_time": active.get("clinical_event_time"),
                            "finding_id": finding.finding_id,
                            "revision_id": active.get("revision_id"),
                            "available_at_txn_serial": active.get("recorded_txn_serial"),
                        },
                    )
                )
        for review in self.reviews:
            items.append(
                (
                    str(review.get("clinical_event_time") or review.get("completed_at") or ""),
                    str(review.get("recorded_txn_serial") or ""),
                    {
                        "kind": "clinician_review",
                        "review_id": review.get("review_id"),
                        "verdict": review.get("verdict"),
                        "available_at_txn_serial": review.get("recorded_txn_serial"),
                    },
                )
            )
        # Clinical time primary; txn serial breaks ties (incl. equal wall-clock commits).
        items.sort(key=lambda t: (t[0], int(t[1]) if str(t[1]).isdigit() else 0))
        return [entry for _, _, entry in items]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "txn_serial_fence": self.txn_serial_fence,
            "timeline": self.timeline(),
            "rule_versions": dict(self.rule_versions),
            "evidence": {
                eid: ev.visible_passage() for eid, ev in self.evidence.items() if ev.visible_passage()
            },
            "findings": {
                fid: f.active_statement() for fid, f in self.findings.items() if f.active_statement()
            },
            "reconciliations": {
                did: d for did, d in self.reconciliations.items() if d.get("status") != "reversed"
            },
            "impacts": [i.to_dict() for i in self.impacts],
            "clinician_reviews": list(self.reviews),
            "task": {"status": self.task_status, "accountable_owner": self.accountable_owner},
            "workflow_policy": dict(self.workflow_policy),
        }


def project_case(
    case_id: str,
    events: List[MedxPersistedEvent],
    *,
    txn_serial_fence: int,
) -> CaseProjection:
    """Rebuild chart state from events without mutating the ledger."""
    projection = CaseProjection(case_id=case_id, txn_serial_fence=txn_serial_fence)
    for event in events:
        projection.event_index_by_id[event.event_id] = event
        et = MedxEventType(event.event_type)
        payload = event.payload
        ts = event.txn_serial

        if et == MedxEventType.CASE_OPENED:
            projection.accountable_owner = str(payload.get("owner") or projection.accountable_owner)
            projection.task_status = str(payload.get("task_status") or "open")
        elif et == MedxEventType.RULE_VERSION_PINNED:
            projection.rule_versions[str(payload["rule_id"])] = str(payload["version"])
        elif et == MedxEventType.WORKFLOW_POLICY_CHANGE:
            projection.workflow_policy.update(payload.get("policy") or {})
        elif et == MedxEventType.EVIDENCE_REVISION:
            eid = str(payload["evidence_id"])
            ev = projection.evidence.setdefault(eid, EvidenceState(evidence_id=eid))
            rid = str(payload["revision_id"])
            ev.revisions[rid] = {
                "revision_id": rid,
                "passage": payload.get("passage"),
                "source_id": payload.get("source_id"),
                "clinical_event_time": payload.get("clinical_event_time") or event.clinical_event_time,
                "recorded_txn_serial": ts,
                "event_id": event.event_id,
            }
        elif et == MedxEventType.EVIDENCE_VERSION_SELECTED:
            eid = str(payload["evidence_id"])
            ev = projection.evidence.setdefault(eid, EvidenceState(evidence_id=eid))
            ev.selected_revision_id = str(payload["revision_id"])
        elif et == MedxEventType.FINDING_REVISION:
            fid = str(payload["finding_id"])
            finding = projection.findings.setdefault(fid, FindingState(finding_id=fid))
            rid = str(payload["revision_id"])
            entry = {
                "finding_id": fid,
                "revision_id": rid,
                "statement": payload.get("statement"),
                "clinical_event_time": payload.get("clinical_event_time") or event.clinical_event_time,
                "recorded_txn_serial": ts,
                "event_id": event.event_id,
                "superseded": False,
                "amends_revision_id": payload.get("amends_revision_id"),
            }
            if payload.get("amends_revision_id"):
                for prev in finding.revisions:
                    if prev.get("revision_id") == payload.get("amends_revision_id"):
                        prev["superseded"] = False  # preserve snapshot at earlier checkpoints
            finding.revisions.append(entry)
            finding.active_revision_id = rid
        elif et == MedxEventType.RECONCILIATION_DECISION:
            did = str(payload["decision_id"])
            projection.reconciliations[did] = {
                **payload,
                "status": "active",
                "recorded_txn_serial": ts,
                "event_id": event.event_id,
            }
        elif et == MedxEventType.RECONCILIATION_REVERSAL:
            target = str(payload.get("decision_id") or "")
            if target in projection.reconciliations:
                # Reversal does not erase prior checkpoints — at earlier fence decision stays active.
                projection.reconciliations[target]["status"] = "reversed"
                projection.reconciliations[target]["reversal_event_id"] = event.event_id
        elif et == MedxEventType.IMPACT_EVENT:
            projection.impacts.append(MedxImpactEvent.from_payload(payload))
        elif et == MedxEventType.CLINICIAN_REVIEW:
            projection.reviews.append(
                {
                    **payload,
                    "recorded_txn_serial": ts,
                    "event_id": event.event_id,
                    "clinical_event_time": payload.get("completed_at") or event.clinical_event_time,
                }
            )
        elif et == MedxEventType.TASK_TRANSITION:
            if payload.get("status"):
                projection.task_status = str(payload["status"])
        elif et == MedxEventType.OWNERSHIP_TRANSFER:
            projection.accountable_owner = str(payload.get("new_owner") or projection.accountable_owner)
        elif et == MedxEventType.OBSERVATION_RECORDED:
            projection.observations.append(
                {
                    **payload,
                    "recorded_txn_serial": ts,
                    "event_id": event.event_id,
                    "clinical_event_time": payload.get("clinical_event_time") or event.clinical_event_time,
                }
            )
    return projection


def project_at_checkpoint_fence(
    case_id: str,
    events: List[MedxPersistedEvent],
    txn_serial_fence: int,
) -> CaseProjection:
    visible = [e for e in events if e.txn_serial <= txn_serial_fence]
    return project_case(case_id, visible, txn_serial_fence=txn_serial_fence)