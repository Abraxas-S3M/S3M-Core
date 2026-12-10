"""Clinician review of specialist proposals — ties change-brief persistence to demo obligations."""

from __future__ import annotations

import json
from typing import Any, Optional
from uuid import uuid4

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.change_brief_service import MedxChangeBriefService
from src.medical.workflow.comparator import SourceLifecycle, compare_cited_field
from src.medical.workflow.constants import COMPARATOR_VERSION
from src.medical.workflow.demo_change_brief_bridge import (
    demo_finding_constants,
    demo_patient_id,
)
from src.medical.workflow.models import (
    ClinicianReviewAction,
    ComparisonDisposition,
    FindingReviewState,
    RouteDecisionStatus,
    SpecialistProposalState,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.store import MedxWorkflowStore
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


STABLE_ROUTE_DECISION_ID = "route-decision-nodule-demo"
_PRODUCER_A = "producer-interval-radiology"
_PRODUCER_B = "producer-interval-guideline"
_PRODUCER_VERSION_A = "medx.producer.interval.v1"
_PRODUCER_VERSION_B = "medx.producer.guideline.v1"


def _proposal_state_for_edge(
    *,
    edge: dict[str, Any],
    latest_revision_id: str,
    pinned_revision_id: str,
    include_restricted: bool,
) -> SpecialistProposalState:
    if bool(edge.get("restricted")) and not include_restricted:
        return SpecialistProposalState.RESTRICTED_EVIDENCE
    if pinned_revision_id != latest_revision_id:
        return SpecialistProposalState.STALE_EVIDENCE
    return SpecialistProposalState.READY


def _disposition_for_candidate(
    *,
    summary: str,
    peer_summaries: list[str],
    source_recommendation: str,
) -> ComparisonDisposition:
    norm = summary.lower()
    if source_recommendation.lower() in norm or "3 month" in norm and "3 month" in source_recommendation.lower():
        if any("6 month" in p.lower() for p in peer_summaries):
            return ComparisonDisposition.DISAGREES_WITH_PEER
        return ComparisonDisposition.ALIGNS_WITH_SOURCE
    if any("6 month" in p.lower() for p in peer_summaries if p != summary):
        return ComparisonDisposition.DISAGREES_WITH_PEER
    if "6 month" in norm:
        return ComparisonDisposition.DISAGREES_WITH_SOURCE
    return ComparisonDisposition.INCONCLUSIVE


class MedxSpecialistReviewService:
    def __init__(self, store: MedxWorkflowStore, change_brief: MedxChangeBriefService) -> None:
        self._store = store
        self._change_brief = change_brief

    @property
    def store(self) -> MedxWorkflowStore:
        return self._store

    def ensure_disagreement_for_material_amendment(
        self,
        *,
        change_amendment_id: str,
        demo_amendment_id: str,
        demo_impact_id: Optional[str],
        evidence_revision_id: str,
        source_fields: dict[str, str],
    ) -> dict[str, Any]:
        """Create or refresh route decision with two disagreeing producer candidates."""
        patient_id = demo_patient_id()
        meta = demo_finding_constants()
        recommendation = source_fields.get("recommendation", "")
        anchors = [
            {"edge_id": meta["edge_rec"], "field_path": "recommendation", "span_anchor": None},
            {"edge_id": meta["edge_nodule"], "field_path": "body", "span_anchor": "8 mm pulmonary nodule"},
        ]
        route = self._store.upsert_route_decision(
            route_decision_id=STABLE_ROUTE_DECISION_ID,
            patient_id=patient_id,
            change_amendment_id=change_amendment_id,
            demo_amendment_id=demo_amendment_id,
            demo_impact_id=demo_impact_id,
            status=RouteDecisionStatus.OPEN,
        )
        summary_a = (
            "Agree with amended report: 3-month CT follow-up appropriate for 8 mm RUL nodule "
            f"({recommendation[:80]}…)"
        )
        summary_b = (
            "Guideline specialist disagrees: maintain 6-month surveillance unless growth; "
            "amended 3-month interval is more aggressive than prior accepted plan."
        )
        cand_a = self._store.upsert_specialist_proposal(
            candidate_id="cand-producer-a-demo",
            route_decision_id=STABLE_ROUTE_DECISION_ID,
            producer_id=_PRODUCER_A,
            producer_version=_PRODUCER_VERSION_A,
            summary=summary_a,
            pinned_evidence_revision_id=evidence_revision_id,
            source_anchors=anchors,
            comparison_state=SpecialistProposalState.READY,
        )
        cand_b = self._store.upsert_specialist_proposal(
            candidate_id="cand-producer-b-demo",
            route_decision_id=STABLE_ROUTE_DECISION_ID,
            producer_id=_PRODUCER_B,
            producer_version=_PRODUCER_VERSION_B,
            summary=summary_b,
            pinned_evidence_revision_id=evidence_revision_id,
            source_anchors=anchors,
            comparison_state=SpecialistProposalState.READY,
        )
        return {
            "route_decision": route,
            "proposals": [cand_a, cand_b],
            "disagreement": True,
        }

    def mark_route_for_reconsideration(self, change_amendment_id: str) -> None:
        route = self._store.get_route_decision(STABLE_ROUTE_DECISION_ID)
        if route is None:
            return
        self._store.set_route_decision_status(STABLE_ROUTE_DECISION_ID, RouteDecisionStatus.RECONSIDERATION)
        latest = self._store.get_latest_source_revision(demo_patient_id(), demo_finding_constants()["source_id"])
        if latest is None:
            return
        for proposal in self._store.list_proposals_for_route(STABLE_ROUTE_DECISION_ID):
            state = (
                SpecialistProposalState.STALE_EVIDENCE
                if proposal["pinned_evidence_revision_id"] != latest["revision_id"]
                else SpecialistProposalState.PENDING_COMPARISON
            )
            self._store.bump_candidate_revision(proposal["candidate_id"], comparison_state=state)

    def route_decision_view(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        route_decision_id: str,
        include_restricted: bool = False,
    ) -> dict[str, Any]:
        if not principal.has_capability(MedxCapability.READ):
            raise HTTPException(status_code=403, detail="MEDX read capability required")
        route = self._store.get_route_decision(route_decision_id)
        if route is None:
            raise HTTPException(status_code=404, detail="Route decision not found")
        if not principal.allows_patient(str(route["patient_id"])):
            raise HTTPException(status_code=403, detail="Patient access denied")

        patient_id = str(route["patient_id"])
        meta = demo_finding_constants()
        latest = self._store.get_latest_source_revision(patient_id, meta["source_id"])
        latest_rev = latest["revision_id"] if latest else None
        latest_fields = json.loads(latest["fields_json"]) if latest else {}

        revisions = self._store.list_finding_revisions(meta["finding_id"])
        prior_review = revisions[-1] if revisions else None
        history = self._store.list_review_history(route_decision_id)

        proposals_out: list[dict[str, Any]] = []
        peer_summaries: list[str] = []
        for raw in self._store.list_proposals_for_route(route_decision_id):
            if int(raw["abstained"]) == 1:
                state = SpecialistProposalState.ABSTAINED
            else:
                state = _proposal_state_for_edge(
                    edge={"restricted": False},
                    latest_revision_id=str(latest_rev or ""),
                    pinned_revision_id=str(raw["pinned_evidence_revision_id"]),
                    include_restricted=include_restricted,
                )
                if str(route["status"]) == RouteDecisionStatus.COMPLETED.value:
                    state = SpecialistProposalState.COMPLETED_REVIEW
            summary = str(raw["summary"])
            if int(raw["abstained"]) != 1:
                peer_summaries.append(summary)
            anchors = json.loads(raw["source_anchors_json"])
            passages: list[dict[str, Any]] = []
            for anchor in anchors:
                edge_row = self._store._conn.execute(
                    "SELECT * FROM evidence_edges WHERE edge_id LIKE ? LIMIT 1",
                    (f"{anchor['edge_id']}%",),
                ).fetchone()
                restricted = bool(edge_row["restricted"]) if edge_row else False
                if restricted and not include_restricted:
                    passages.append(
                        {
                            "field_path": anchor["field_path"],
                            "restricted": True,
                            "before_passage": None,
                            "after_passage": None,
                        }
                    )
                    state = SpecialistProposalState.RESTRICTED_EVIDENCE
                else:
                    comp = compare_cited_field(
                        predecessor_fields=latest_fields,
                        successor_fields=latest_fields,
                        field_path=str(anchor["field_path"]),
                        span_anchor=anchor.get("span_anchor"),
                        predecessor_lifecycle=SourceLifecycle(latest["lifecycle"]) if latest else SourceLifecycle.ACTIVE,
                        successor_lifecycle=SourceLifecycle(latest["lifecycle"]) if latest else SourceLifecycle.ACTIVE,
                    )
                    passages.append(
                        {
                            "field_path": anchor["field_path"],
                            "restricted": restricted,
                            "passage": comp.after_passage,
                            "comparison_kind": comp.kind.value,
                        }
                    )
            disposition = None
            if int(raw["abstained"]) != 1 and latest_fields:
                disposition = _disposition_for_candidate(
                    summary=summary,
                    peer_summaries=[p for p in peer_summaries if p != summary],
                    source_recommendation=str(latest_fields.get("recommendation", "")),
                ).value
            if any(p.get("restricted") for p in passages):
                state = SpecialistProposalState.RESTRICTED_EVIDENCE
            proposals_out.append(
                {
                    "candidate_id": raw["candidate_id"],
                    "producer_id": raw["producer_id"],
                    "producer_version": raw["producer_version"],
                    "candidate_revision": int(raw["candidate_revision"]),
                    "summary": summary,
                    "comparison_state": state.value,
                    "comparison_disposition": disposition,
                    "pinned_evidence_revision_id": raw["pinned_evidence_revision_id"],
                    "passages": passages,
                    "abstained": bool(int(raw["abstained"])),
                }
            )

        brief = self._change_brief.patient_change_brief(
            patient_id=patient_id,
            reviewer_id=principal.actor_id,
            include_restricted=include_restricted,
        )
        change_group = brief["groups"][-1] if brief.get("groups") else None

        return {
            "synthetic": True,
            "route_decision_id": route_decision_id,
            "status": route["status"],
            "demo_amendment_id": route.get("demo_amendment_id"),
            "demo_impact_id": route.get("demo_impact_id"),
            "change_amendment_id": route["change_amendment_id"],
            "comparator_version": COMPARATOR_VERSION,
            "current_evidence_revision_id": latest_rev,
            "original_source_fields": latest_fields,
            "prior_finding_revision": prior_review,
            "review_history": history,
            "proposals": proposals_out,
            "disagreement": len([p for p in proposals_out if not p["abstained"]]) >= 2,
            "change_brief_excerpt": change_group,
            "read_only_history": True,
            "principal_actor": principal.actor_id,
        }

    def submit_review_command(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        route_decision_id: str,
        action: ClinicianReviewAction,
        expected_candidate_id: Optional[str],
        expected_candidate_revision: Optional[int],
        expected_evidence_revision_id: str,
        corrected_summary: Optional[str] = None,
        dismiss_reason: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        follow_up: Optional[dict[str, Any]] = None,
        include_restricted: bool = False,
    ) -> dict[str, Any]:
        if not principal.has_capability(MedxCapability.REVIEW):
            raise HTTPException(status_code=403, detail="MEDX review capability required")
        if idempotency_key:
            existing = self._store.get_review_command_by_idempotency(idempotency_key)
            if existing is not None:
                return {
                    "deduplicated": True,
                    "command": existing,
                    "view": self.route_decision_view(
                        principal=principal,
                        route_decision_id=route_decision_id,
                        include_restricted=include_restricted,
                    ),
                }

        route = self._store.get_route_decision(route_decision_id)
        if route is None:
            raise HTTPException(status_code=404, detail="Route decision not found")
        if not principal.allows_patient(str(route["patient_id"])):
            raise HTTPException(status_code=403, detail="Patient access denied")
        if str(route["status"]) == RouteDecisionStatus.COMPLETED.value and action == ClinicianReviewAction.ACCEPT:
            raise HTTPException(status_code=409, detail="Route decision already completed")

        patient_id = str(route["patient_id"])
        meta = demo_finding_constants()
        latest = self._store.get_latest_source_revision(patient_id, meta["source_id"])
        if latest is None:
            raise HTTPException(status_code=409, detail="Source revision missing")

        latest_rev_id = str(latest["revision_id"])
        if expected_evidence_revision_id != latest_rev_id and action in {
            ClinicianReviewAction.ACCEPT,
            ClinicianReviewAction.CORRECT,
        }:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "stale_evidence",
                    "message": "Supporting evidence changed during review — refresh comparison before accepting.",
                    "current_evidence_revision_id": latest_rev_id,
                    "view": self.route_decision_view(
                        principal=principal,
                        route_decision_id=route_decision_id,
                        include_restricted=include_restricted,
                    ),
                },
            )
        evidence_revision_for_accept = latest_rev_id
        refreshed = False

        candidate_row = None
        if expected_candidate_id:
            candidate_row = self._store.get_specialist_proposal(expected_candidate_id)
            if candidate_row is None:
                raise HTTPException(status_code=404, detail="Candidate not found")
            if (
                expected_candidate_revision is not None
                and int(candidate_row["candidate_revision"]) != int(expected_candidate_revision)
            ):
                raise HTTPException(status_code=409, detail="Candidate revision mismatch — refresh comparison")

        brief = self._change_brief.patient_change_brief(patient_id=patient_id, include_restricted=include_restricted)
        checkpoint_seq = brief["groups"][-1]["event_seq"] if brief.get("groups") else 0

        disposition: Optional[str] = None
        producer_version: Optional[str] = None
        accepted_anchors: list[dict[str, Any]] = []
        if candidate_row is not None:
            producer_version = str(candidate_row["producer_version"])
            accepted_anchors = json.loads(candidate_row["source_anchors_json"])
            disposition = _disposition_for_candidate(
                summary=str(candidate_row["summary"]),
                peer_summaries=[
                    str(p["summary"])
                    for p in self._store.list_proposals_for_route(route_decision_id)
                    if p["candidate_id"] != expected_candidate_id
                ],
                source_recommendation=str(json.loads(latest["fields_json"]).get("recommendation", "")),
            ).value

        resulting_revision_id: Optional[str] = None
        review_state = FindingReviewState.PENDING_REVIEW
        summary_text = corrected_summary or (str(candidate_row["summary"]) if candidate_row else "")
        rationale = ""

        if action == ClinicianReviewAction.ACCEPT:
            review_state = FindingReviewState.APPROVED
            rationale = "Accepted specialist proposal as reviewed finding."
        elif action == ClinicianReviewAction.CORRECT:
            if not corrected_summary:
                raise HTTPException(status_code=400, detail="corrected_summary required for correct action")
            review_state = FindingReviewState.APPROVED
            rationale = f"Corrected proposal before acceptance: {corrected_summary[:240]}"
        elif action == ClinicianReviewAction.DEFER:
            review_state = FindingReviewState.DEFERRED
            rationale = "Deferred clinician decision pending further review."
        elif action == ClinicianReviewAction.REQUEST_EVIDENCE:
            review_state = FindingReviewState.PENDING_REVIEW
            rationale = "Additional evidence requested before acceptance."
        elif action == ClinicianReviewAction.DISMISS:
            review_state = FindingReviewState.DISMISSED
            rationale = (dismiss_reason or "").strip() or "Dismissed without acceptance."

        if action in {ClinicianReviewAction.ACCEPT, ClinicianReviewAction.CORRECT}:
            resulting_revision_id = f"find-rev-{uuid4().hex[:12]}"
            base_rev = revisions[-1]["finding_revision_id"] if (revisions := self._store.list_finding_revisions(meta["finding_id"])) else meta["finding_revision_v1"]
            self._store.append_finding_revision(
                finding_id=meta["finding_id"],
                finding_revision_id=resulting_revision_id,
                summary=summary_text,
                review_state=review_state,
                clinician_id=principal.actor_id,
                rationale=rationale,
                predecessor_revision_id=str(base_rev),
            )
            self._store.copy_edges_to_revision(from_revision_id=str(base_rev), to_revision_id=resulting_revision_id)
            for anchor in accepted_anchors:
                edge_prefix = str(anchor["edge_id"])
                rows = self._store._conn.execute(
                    "SELECT edge_id FROM evidence_edges WHERE finding_revision_id = ? AND edge_id LIKE ?",
                    (resulting_revision_id, f"{edge_prefix}%"),
                ).fetchall()
                for row in rows:
                    self._store.update_edge_pinned_revision(str(row["edge_id"]), latest_rev_id)

        command_id = str(uuid4())
        snapshot = self.route_decision_view(
            principal=principal,
            route_decision_id=route_decision_id,
            include_restricted=include_restricted,
        )
        command = self._store.record_clinician_review_command(
            command_id=command_id,
            route_decision_id=route_decision_id,
            actor_id=principal.actor_id,
            action=action,
            idempotency_key=idempotency_key,
            expected_candidate_id=expected_candidate_id,
            expected_candidate_revision=expected_candidate_revision,
            expected_evidence_revision_id=evidence_revision_for_accept,
            comparison_disposition=disposition,
            evidence_checkpoint_event_seq=checkpoint_seq,
            producer_version=producer_version,
            accepted_source_anchors=accepted_anchors,
            payload={
                "refreshed_comparison": refreshed,
                "prior_expected_evidence_revision_id": expected_evidence_revision_id,
                "corrected_summary": corrected_summary,
                "dismiss_reason": dismiss_reason,
            },
            resulting_finding_revision_id=resulting_revision_id,
        )
        if resulting_revision_id:
            self._store.append_review_history(
                route_decision_id=route_decision_id,
                finding_id=meta["finding_id"],
                finding_revision_id=resulting_revision_id,
                actor_id=principal.actor_id,
                action=action,
                snapshot=snapshot,
            )

        if action in {ClinicianReviewAction.ACCEPT, ClinicianReviewAction.CORRECT}:
            self._store.set_route_decision_status(route_decision_id, RouteDecisionStatus.COMPLETED)
            if expected_candidate_id:
                self._store.bump_candidate_revision(
                    expected_candidate_id,
                    comparison_state=SpecialistProposalState.COMPLETED_REVIEW,
                )

        follow_up_result: Optional[dict[str, Any]] = None
        if follow_up and follow_up.get("propose_follow_up"):
            if action not in {ClinicianReviewAction.ACCEPT, ClinicianReviewAction.CORRECT}:
                # Rejected or dismissed drafts must not reopen follow-up obligations.
                follow_up = None
        if follow_up and follow_up.get("propose_follow_up"):
            migrate_schema()
            migrate_demo = get_medx_workflow_connection()
            reason = str(follow_up.get("reason") or "Reviewed finding requires follow-up obligation.")
            owner = str(follow_up.get("owner_actor_id") or principal.actor_id)
            row = migrate_demo.execute(
                """
                SELECT task_id FROM medx_follow_up_task
                WHERE patient_id = ? AND obligation_key = 'imaging-nodule-followup'
                """,
                (patient_id,),
            ).fetchone()
            if row is not None:
                task_id = str(row["task_id"])
                migrate_demo.execute(
                    """
                    UPDATE medx_follow_up_task
                    SET status = 'open', reopen_reason = ?, owner_actor_id = ?,
                        acknowledged_at = NULL, acknowledged_by = NULL
                    WHERE task_id = ?
                    """,
                    (reason, owner, task_id),
                )
                migrate_demo.commit()
                follow_up_result = {"task_id": task_id, "reopened": True, "reason": reason, "owner_actor_id": owner}

        return {
            "synthetic": True,
            "command": command,
            "refreshed_comparison": refreshed,
            "resulting_finding_revision_id": resulting_revision_id,
            "follow_up": follow_up_result,
            "view": self.route_decision_view(
                principal=principal,
                route_decision_id=route_decision_id,
                include_restricted=include_restricted,
            ),
        }


def refresh_proposal_comparisons(service: MedxSpecialistReviewService, route_decision_id: str) -> dict[str, Any]:
    """Re-pin proposal comparison state to the latest source revision (explicit refresh)."""
    route = service.store.get_route_decision(route_decision_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Route decision not found")
    patient_id = str(route["patient_id"])
    meta = demo_finding_constants()
    latest = service.store.get_latest_source_revision(patient_id, meta["source_id"])
    if latest is None:
        raise HTTPException(status_code=409, detail="No source revision")
    updated: list[dict[str, Any]] = []
    for proposal in service.store.list_proposals_for_route(route_decision_id):
        state = (
            SpecialistProposalState.READY
            if proposal["pinned_evidence_revision_id"] == latest["revision_id"]
            else SpecialistProposalState.STALE_EVIDENCE
        )
        service.store.upsert_specialist_proposal(
            candidate_id=str(proposal["candidate_id"]),
            route_decision_id=route_decision_id,
            producer_id=str(proposal["producer_id"]),
            producer_version=str(proposal["producer_version"]),
            summary=str(proposal["summary"]),
            pinned_evidence_revision_id=str(latest["revision_id"]),
            source_anchors=json.loads(proposal["source_anchors_json"]),
            abstained=bool(int(proposal["abstained"])),
            comparison_state=state,
            candidate_revision=int(proposal["candidate_revision"]),
        )
        updated.append({"candidate_id": proposal["candidate_id"], "comparison_state": state.value})
    return {"route_decision_id": route_decision_id, "evidence_revision_id": latest["revision_id"], "proposals": updated}