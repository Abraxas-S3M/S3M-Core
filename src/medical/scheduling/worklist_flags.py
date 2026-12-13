"""Resolve worklist item flags from existing MEDX stores (read-only, no model calls)."""

from __future__ import annotations

import json
from typing import List, Optional

from src.medical.pet.store import PatientEvidenceStore
from src.medical.scheduling.store import SchedulingStore
from src.medical.scheduling.worklist_models import FlagSeverity, WorklistFlag
from src.medical.workflow.repository import WorkflowRepository


def _severity_map(raw: str) -> FlagSeverity:
    token = (raw or "").strip().lower()
    if token in {"critical", "contraindicated"}:
        return "critical"
    if token in {"major", "caution", "warning", "abnormal"}:
        return "warning"
    return "info"


def flags_from_workflow_findings(
    repo: Optional[WorkflowRepository],
    *,
    tenant_id: str,
    patient_id: str,
) -> List[WorklistFlag]:
    if repo is None:
        return []
    out: List[WorklistFlag] = []
    for row in repo.list_findings(tenant_id=tenant_id, patient_id=patient_id):
        if str(row.get("lifecycle_state")) != "pending_review":
            continue
        label = str(row.get("claim_type") or row.get("finding_kind") or "Draft ready")
        out.append(WorklistFlag(kind="draft_ready", label=label, severity="info"))
    return out


def flags_from_result_observations(store: Optional[PatientEvidenceStore], *, patient_id: str) -> List[WorklistFlag]:
    if store is None:
        return []
    rows = store.connection.execute(
        """
        SELECT payload_json FROM source_revisions
        WHERE patient_id = ?
        ORDER BY commit_seq DESC
        LIMIT 40;
        """,
        (patient_id,),
    ).fetchall()
    out: List[WorklistFlag] = []
    for row in rows:
        try:
            payload = json.loads(str(row["payload_json"]))
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        flag = payload.get("medx_result_flag") or payload.get("medx_worklist_flag")
        if isinstance(flag, dict):
            kind = str(flag.get("kind") or "")
            if kind not in {"critical_result", "abnormal_result", "pregnancy", "precision"}:
                continue
            out.append(
                WorklistFlag(
                    kind=kind,  # type: ignore[arg-type]
                    label=str(flag.get("label") or "Flagged result"),
                    severity=_severity_map(str(flag.get("severity") or kind)),
                )
            )
    return out


def flags_from_interaction_cache(sched_store: SchedulingStore, *, patient_id: str) -> List[WorklistFlag]:
    cached = sched_store.get_interaction_cache(patient_id)
    if not cached:
        return []
    out: List[WorklistFlag] = []
    for item in cached:
        if not isinstance(item, dict):
            continue
        sev = _severity_map(str(item.get("severity") or "caution"))
        out.append(
            WorklistFlag(
                kind="interaction",
                label=str(item.get("label") or item.get("message") or "Interaction finding"),
                severity=sev,
            )
        )
    return out


def collect_patient_flags(
    *,
    tenant_id: str,
    patient_id: str,
    scheduling_store: SchedulingStore,
    workflow_repo: Optional[WorkflowRepository] = None,
    evidence_store: Optional[PatientEvidenceStore] = None,
) -> List[WorklistFlag]:
    combined: List[WorklistFlag] = []
    combined.extend(flags_from_workflow_findings(workflow_repo, tenant_id=tenant_id, patient_id=patient_id))
    combined.extend(flags_from_result_observations(evidence_store, patient_id=patient_id))
    combined.extend(flags_from_interaction_cache(scheduling_store, patient_id=patient_id))
    return combined
