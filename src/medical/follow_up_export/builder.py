"""Assemble versioned export drafts from workbench case checkpoint, reviewed finding, and obligation."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCheckpoint
from src.medical.follow_up.models import ObligationAction
from src.medical.follow_up.service import FollowUpInboxService
from src.medical.follow_up_export.authz import build_authorized_document, filter_source_versions_for_principal
from src.medical.follow_up_export.constants import EXPORT_SCHEMA_VERSION, SYNTHETIC_LABEL
from src.medical.follow_up_export.destination import ExportDestination, apply_field_allowlist
from src.medical.follow_up_export.errors import FollowUpExportError
from src.medical.follow_up_export.models import DraftState, FollowUpSummaryDraft, SourceBinding
from src.medical.patient_companion.follow_up_domain_models import InformationRequestStatus
from src.medical.patient_companion.repository import PatientCompanionRepository
from src.medical.workflow.access import require_patient
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.repository import WorkflowRepository


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_digest(document: Dict[str, Any]) -> str:
    material = json.dumps(document, separators=(",", ":"), sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def resolve_current_checkpoint(
    replay: MedxCaseReplayService,
    *,
    case_id: str,
    checkpoint_id: Optional[str] = None,
) -> MedxCheckpoint:
    store = replay.store
    if checkpoint_id:
        cp = store.get_checkpoint(checkpoint_id)
        if cp is None or cp.case_id != case_id:
            raise FollowUpExportError(f"checkpoint {checkpoint_id!r} not found for case {case_id!r}")
        return cp
    checkpoints = store.list_checkpoints(case_id)
    if not checkpoints:
        raise FollowUpExportError(f"case {case_id!r} has no durable checkpoint")
    return max(checkpoints, key=lambda c: c.txn_serial)


def _collect_unresolved_questions(
    companion_repo: PatientCompanionRepository,
    *,
    obligation_id: str,
    explicit: List[str],
) -> List[str]:
    questions = [q.strip() for q in explicit if q and q.strip()]
    for req in companion_repo.list_requests_for_obligation(obligation_id):
        if req.status != InformationRequestStatus.ACTIVE:
            continue
        wording = (req.patient_visible_wording or req.purpose or "").strip()
        if wording and wording not in questions:
            questions.append(wording)
    return questions


def _reviewed_finding_from_workflow(
    workflow_repo: WorkflowRepository,
    *,
    tenant_id: str,
    finding_id: str,
) -> Tuple[str, str, str, int, List[Dict[str, Any]], Optional[str], str]:
    detail = workflow_repo.latest_finding_revision(tenant_id=tenant_id, finding_id=finding_id)
    reviews = workflow_repo.list_reviews(tenant_id=tenant_id, finding_id=finding_id)
    if not reviews:
        raise FollowUpExportError("workflow finding has no clinician review")
    latest_review = reviews[-1]
    claim = detail.get("claim") or {}
    summary_parts: List[str] = []
    if isinstance(claim, dict):
        for key in ("statement", "conclusion", "summary", "display"):
            val = claim.get(key)
            if val:
                summary_parts.append(str(val))
    if not summary_parts:
        summary_parts.append(str(detail.get("finding_kind") or finding_id))
    sources: List[Dict[str, Any]] = []
    for edge in detail.get("edges") or []:
        sources.append(
            {
                "source_id": edge.get("source_id") or edge.get("source_namespace") or "",
                "revision_id": edge.get("evidence_revision_id") or "",
                "restricted": bool(edge.get("restricted")),
                "resource_type": edge.get("resource_type"),
                "opaque_revision": edge.get("opaque_revision"),
            }
        )
    finding_kind = str(detail.get("finding_kind") or "workflow_finding")
    return (
        " ".join(summary_parts),
        str(latest_review["decision"]),
        str(latest_review["reviewed_at"]),
        int(detail["revision_number"]),
        sources,
        str(detail["revision_id"]),
        finding_kind,
    )


def _reviewed_finding_from_follow_up(
    follow_up: FollowUpInboxService,
    *,
    finding_id: str,
    obligation_id: str,
) -> Tuple[str, str, str, int, List[Dict[str, Any]], Optional[str], str]:
    repo = follow_up._repo  # noqa: SLF001 — builder composes durable stores for synthetic export
    finding = repo.get_finding(finding_id)
    if finding is None:
        raise FollowUpExportError(f"finding {finding_id!r} not found in follow-up store")
    transitions = repo.list_transitions(obligation_id)
    review_actions = {
        ObligationAction.RESULT_REVIEW,
        ObligationAction.CLOSE,
    }
    reviewed = [t for t in transitions if t.action in review_actions]
    if not reviewed:
        raise FollowUpExportError("obligation has no recorded result review for export")
    latest = reviewed[-1]
    reviewed_at = str(latest.occurred_at)
    return (
        f"{finding.conclusion} — {finding.recommendation}".strip(" —"),
        "reviewed",
        reviewed_at,
        int(finding.revision),
        [{"source_id": f"urn:medx:follow-up:finding:{finding_id}", "revision_id": str(finding.revision)}],
        None,
        finding.finding_type,
    )


class FollowUpSummaryDraftBuilder:
    """Workbench export composer — never emits medication orders or automated treatment decisions."""

    def __init__(
        self,
        *,
        follow_up: FollowUpInboxService,
        replay: MedxCaseReplayService,
        workflow_repo: Optional[WorkflowRepository] = None,
        companion_repo: Optional[PatientCompanionRepository] = None,
    ) -> None:
        self._follow_up = follow_up
        self._replay = replay
        self._workflow_repo = workflow_repo
        self._companion_repo = companion_repo

    def _companion(self, follow_up: FollowUpInboxService) -> PatientCompanionRepository:
        if self._companion_repo is not None:
            return self._companion_repo
        return PatientCompanionRepository(db_path=follow_up._repo.db_path)  # noqa: SLF001

    def create_draft(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        case_id: str,
        obligation_id: str,
        destination: ExportDestination,
        workflow_finding_id: Optional[str] = None,
        checkpoint_id: Optional[str] = None,
        recorded_unresolved_questions: Optional[List[str]] = None,
        prior_draft_id: Optional[str] = None,
        prior_version: int = 0,
    ) -> FollowUpSummaryDraft:
        obligation_view = self._follow_up.get_obligation(obligation_id)
        patient_id = str(obligation_view["patient_id"])
        finding_id = str(obligation_view["finding_id"])
        require_patient(principal, patient_id)

        checkpoint = resolve_current_checkpoint(
            self._replay, case_id=case_id, checkpoint_id=checkpoint_id
        )
        unresolved = _collect_unresolved_questions(
            self._companion(self._follow_up),
            obligation_id=obligation_id,
            explicit=recorded_unresolved_questions or [],
        )

        finding_kind = "follow_up_finding"
        if workflow_finding_id and self._workflow_repo is not None:
            (
                summary,
                decision,
                reviewed_at,
                finding_revision,
                source_versions,
                workflow_revision_id,
                finding_kind,
            ) = _reviewed_finding_from_workflow(
                self._workflow_repo,
                tenant_id=principal.tenant_id,
                finding_id=workflow_finding_id,
            )
            finding_id = workflow_finding_id
        else:
            (
                summary,
                decision,
                reviewed_at,
                finding_revision,
                source_versions,
                workflow_revision_id,
                finding_kind,
            ) = _reviewed_finding_from_follow_up(
                self._follow_up,
                finding_id=finding_id,
                obligation_id=obligation_id,
            )

        visible_sources, withheld_sources = filter_source_versions_for_principal(principal, source_versions)
        binding = SourceBinding(
            obligation_revision=int(obligation_view["revision"]),
            finding_revision=finding_revision,
            workflow_finding_revision_id=workflow_revision_id,
            case_checkpoint_id=checkpoint.checkpoint_id,
            case_txn_serial=int(checkpoint.txn_serial),
            source_versions_digest=canonical_digest(
                {"sources": visible_sources, "withheld": withheld_sources}
            ),
        )

        draft_id = prior_draft_id or str(uuid4())
        draft_version = prior_version + 1 if prior_draft_id else 1
        now = _utc_now()

        draft = FollowUpSummaryDraft(
            draft_id=draft_id,
            draft_version=draft_version,
            tenant_id=principal.tenant_id,
            case_id=case_id,
            patient_id=patient_id,
            obligation_id=obligation_id,
            finding_id=finding_id,
            finding_kind=finding_kind,
            destination_id=destination.destination_id,
            state=DraftState.PENDING_APPROVAL,
            created_at=now,
            created_by=principal.actor_id,
            updated_at=now,
            workbench_case_id=case_id,
            case_checkpoint_id=checkpoint.checkpoint_id,
            case_checkpoint_label=checkpoint.label,
            accountable_owner_id=str(obligation_view["accountable_owner_id"]),
            follow_up_status=str(obligation_view["status"]),
            reviewed_at=reviewed_at,
            review_decision=decision,
            reviewed_finding_summary=summary,
            unresolved_questions=unresolved,
            source_versions=visible_sources,
            source_binding=binding,
        )
        preview = build_receiver_preview(
            principal,
            draft=draft,
            destination=destination,
            finding_meta=None,
        )
        draft.receiver_preview_digest = canonical_digest(preview)
        return draft


def build_receiver_preview(
    principal: MedxWorkflowPrincipal,
    *,
    draft: FollowUpSummaryDraft,
    destination: ExportDestination,
    finding_meta: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Exact bytes the simulated hospital endpoint will receive (post allowlist, post authz)."""
    canonical: Dict[str, Any] = {
        "export_schema_version": EXPORT_SCHEMA_VERSION,
        "synthetic_label": SYNTHETIC_LABEL,
        "destination_id": destination.destination_id,
        "case_checkpoint_id": draft.case_checkpoint_id,
        "case_id": draft.case_id,
        "patient_id": draft.patient_id,
        "obligation_id": draft.obligation_id,
        "finding_id": draft.finding_id,
        "finding_kind": draft.finding_kind,
        "reviewed_finding_summary": draft.reviewed_finding_summary,
        "review_decision": draft.review_decision,
        "reviewed_at": draft.reviewed_at,
        "accountable_owner_id": draft.accountable_owner_id,
        "follow_up_status": draft.follow_up_status,
        "unresolved_questions": list(draft.unresolved_questions),
        "source_versions": list(draft.source_versions),
        "excluded_categories": sorted(destination.excluded_content_categories),
    }
    authorized = build_authorized_document(
        principal,
        canonical=canonical,
        source_versions=list(draft.source_versions),
        finding_meta=finding_meta,
    )
    # Receiver contract never includes internal withhold diagnostics.
    authorized.pop("_authorization_withheld", None)
    preview = apply_field_allowlist(authorized, destination)
    return preview