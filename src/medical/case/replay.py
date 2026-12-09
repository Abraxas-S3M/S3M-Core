"""Read-only MEDX historical replay and checkpoint comparison."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from src.medical.case.authz import MedxViewerGrants, filter_projection_for_viewer
from src.medical.case.projector import CaseProjection, project_at_checkpoint_fence
from src.medical.case.store import MedxCaseStore, MedxCheckpoint


@dataclass
class _ReplayCacheEntry:
    payload: Dict[str, Any]


class MedxCaseReplayService:
    """Reconstruct snapshots at durable checkpoints; performs zero workflow writes."""

    def __init__(self, store: MedxCaseStore) -> None:
        self._store = store
        self._cache: Dict[Tuple[str, str, str], _ReplayCacheEntry] = {}

    @property
    def store(self) -> MedxCaseStore:
        return self._store

    def list_checkpoints(self, case_id: str) -> List[Dict[str, Any]]:
        return [
            {
                "checkpoint_id": cp.checkpoint_id,
                "case_id": cp.case_id,
                "txn_serial": cp.txn_serial,
                "label": cp.label,
                "review_id": cp.review_id,
                "created_at": cp.created_at,
            }
            for cp in self._store.list_checkpoints(case_id)
        ]

    def _load_projection(self, checkpoint: MedxCheckpoint) -> CaseProjection:
        with self._store.read_snapshot() as conn:
            events = self._store.fetch_events_through(
                checkpoint.case_id, checkpoint.txn_serial, conn=conn
            )
        return project_at_checkpoint_fence(checkpoint.case_id, events, checkpoint.txn_serial)

    def snapshot_at_checkpoint(
        self,
        checkpoint_id: str,
        grants: MedxViewerGrants,
        *,
        use_cache: bool = True,
    ) -> Dict[str, Any]:
        cp = self._store.get_checkpoint(checkpoint_id)
        if cp is None:
            raise KeyError(f"unknown checkpoint: {checkpoint_id}")
        cache_key = (cp.case_id, checkpoint_id, grants.cache_key_fragment())
        if use_cache and cache_key in self._cache:
            return self._cache[cache_key].payload

        projection = self._load_projection(cp)
        raw = projection.to_dict()
        payload = {
            "mode": "historical",
            "checkpoint": {
                "checkpoint_id": cp.checkpoint_id,
                "label": cp.label,
                "txn_serial": cp.txn_serial,
                "review_id": cp.review_id,
            },
            "return_to_current_href": f"/api/medx/cases/{cp.case_id}/current",
            "workflow_actions_enabled": False,
            "chart": filter_projection_for_viewer(raw, grants),
        }
        if use_cache:
            self._cache[cache_key] = _ReplayCacheEntry(payload=payload)
        return payload

    def current_chart(
        self, case_id: str, grants: MedxViewerGrants, *, use_cache: bool = True
    ) -> Dict[str, Any]:
        events = self._store.fetch_events_as_of_current(case_id)
        if not events:
            raise KeyError(f"unknown case: {case_id}")
        fence = max(e.txn_serial for e in events)
        projection = project_at_checkpoint_fence(case_id, events, fence)
        raw = projection.to_dict()
        return {
            "mode": "current",
            "checkpoint": None,
            "workflow_actions_enabled": True,
            "chart": filter_projection_for_viewer(raw, grants),
        }

    def compare_checkpoints(
        self,
        from_checkpoint_id: str,
        to_checkpoint_id: str,
        grants: MedxViewerGrants,
    ) -> Dict[str, Any]:
        cp_from = self._store.get_checkpoint(from_checkpoint_id)
        cp_to = self._store.get_checkpoint(to_checkpoint_id)
        if cp_from is None or cp_to is None:
            raise KeyError("checkpoint not found")
        if cp_from.case_id != cp_to.case_id:
            raise ValueError("checkpoints must belong to the same case")

        proj_from = self._load_projection(cp_from)
        proj_to = self._load_projection(cp_to)
        changes = _diff_projections(proj_from, proj_to)
        return {
            "case_id": cp_from.case_id,
            "from_checkpoint": {"checkpoint_id": from_checkpoint_id, "label": cp_from.label},
            "to_checkpoint": {"checkpoint_id": to_checkpoint_id, "label": cp_to.label},
            "changes": changes,
            "authorization_scope": MedxViewerGrants.from_role(grants.role).cache_key_fragment(),
        }


def _diff_projections(left: CaseProjection, right: CaseProjection) -> List[Dict[str, Any]]:
    changes: List[Dict[str, Any]] = []

    left_ev = left.to_dict().get("evidence") or {}
    right_ev = right.to_dict().get("evidence") or {}
    for eid in sorted(set(left_ev) | set(right_ev)):
        if left_ev.get(eid) != right_ev.get(eid):
            event_id = _explain_change(right, "evidence", eid)
            changes.append(
                {
                    "entity_type": "evidence",
                    "entity_id": eid,
                    "before": left_ev.get(eid),
                    "after": right_ev.get(eid),
                    "explaining_event_id": event_id,
                }
            )

    left_f = left.to_dict().get("findings") or {}
    right_f = right.to_dict().get("findings") or {}
    for fid in sorted(set(left_f) | set(right_f)):
        if left_f.get(fid) != right_f.get(fid):
            changes.append(
                {
                    "entity_type": "finding",
                    "entity_id": fid,
                    "before": left_f.get(fid),
                    "after": right_f.get(fid),
                    "explaining_event_id": _explain_change(right, "finding", fid),
                }
            )

    if left.task_status != right.task_status or left.accountable_owner != right.accountable_owner:
        changes.append(
            {
                "entity_type": "obligation",
                "entity_id": "case_task",
                "before": {"status": left.task_status, "owner": left.accountable_owner},
                "after": {"status": right.task_status, "owner": right.accountable_owner},
                "explaining_event_id": _latest_event_id(right),
            }
        )

  # Attach impact references (Prompt 04) where entity matches.
    for change in changes:
        etype = change["entity_type"]
        eid = change["entity_id"]
        related = [
            i.to_dict()
            for i in right.impacts
            if i.affected_entity_type == etype and i.affected_entity_id == eid
        ]
        change["impact_events"] = related

    return changes


def _explain_change(projection: CaseProjection, entity_type: str, entity_id: str) -> Optional[str]:
    if entity_type == "evidence":
        ev = projection.evidence.get(entity_id)
        if ev and ev.selected_revision_id:
            rev = ev.revisions.get(ev.selected_revision_id)
            if rev:
                return rev.get("event_id")
    if entity_type == "finding":
        f = projection.findings.get(entity_id)
        active = f.active_statement() if f else None
        if active:
            return active.get("event_id")
    return _latest_event_id(projection)


def _latest_event_id(projection: CaseProjection) -> Optional[str]:
    if not projection.event_index_by_id:
        return None
    last = max(projection.event_index_by_id.values(), key=lambda e: (e.txn_serial, e.event_index))
    return last.event_id