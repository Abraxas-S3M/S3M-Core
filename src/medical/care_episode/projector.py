"""Read-only projection of a compact episode timeline from member links and live workflow state."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from src.medical.care_episode.models import (
    AssociationState,
    CareEpisodeRecord,
    EpisodeMemberLink,
    EpisodeTimeline,
    MemberKind,
    MilestoneKind,
    SourceRef,
    TimelineEvent,
)
from src.medical.follow_up.models import ObligationStatus


def _source_for_link(link: EpisodeMemberLink) -> SourceRef:
    if link.provenance.source_ref is not None:
        return link.provenance.source_ref
    return SourceRef(
        store="care_episode",
        entity_type=link.member_kind.value,
        entity_id=link.member_key,
    )


def build_timeline(
    episode: CareEpisodeRecord,
    links: List[EpisodeMemberLink],
    *,
    obligations_by_id: Dict[str, Dict[str, Any]],
    encounter_status_by_id: Dict[str, str],
    grants_denied_sources: Optional[Set[str]] = None,
) -> EpisodeTimeline:
    """Assemble milestones without altering upstream objects."""
    denied = grants_denied_sources or set()
    milestones: List[TimelineEvent] = []
    open_obligations: List[Dict[str, Any]] = []
    unresolved: List[Dict[str, Any]] = []
    visit_ids: Set[str] = set()
    visit_completed: List[str] = []

    for link in links:
        if link.association_state in (AssociationState.UNCERTAIN, AssociationState.MISSING_ENCOUNTER_ID):
            unresolved.append(
                {
                    "link_id": link.link_id,
                    "member_kind": link.member_kind.value,
                    "member_key": link.member_key,
                    "association_state": link.association_state.value,
                    "review_hint": "confirm or reverse link before closing episode",
                }
            )
        src = _source_for_link(link)
        if src.store in denied:
            continue
        if link.member_kind == MemberKind.REPORT and (
            "radiology" in denied or "src-radiology" in denied
        ):
            continue

        why = link.provenance.rationale or link.provenance.basis.value
        at = link.provenance.recorded_at
        enc_id: Optional[str] = None
        if link.member_kind == MemberKind.ENCOUNTER:
            visit_ids.add(link.member_key)
            status = encounter_status_by_id.get(link.member_key, "unknown")
            if status == "finished":
                visit_completed.append(link.member_key)
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.REPORT_RECEIVED,
                    at=at,
                    label=f"Encounter {link.member_key}",
                    why=f"{why} (visit status: {status})",
                    source_ref=src,
                    link_id=link.link_id,
                    encounter_id=link.member_key,
                )
            )
            continue

        if link.member_kind == MemberKind.REPORT:
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.REPORT_RECEIVED,
                    at=at,
                    label="Imaging report",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                    encounter_id=enc_id,
                )
            )
        elif link.member_kind == MemberKind.FINDING:
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.REPORT_RECEIVED,
                    at=at,
                    label="Workflow finding",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                )
            )
        elif link.member_kind == MemberKind.CLINICIAN_REVIEW:
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.CLINICIAN_REVIEW,
                    at=at,
                    label="Clinician review",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                )
            )
        elif link.member_kind == MemberKind.OBLIGATION:
            ob = obligations_by_id.get(link.member_key)
            if ob and ob.get("status") == ObligationStatus.OPEN.value:
                open_obligations.append(ob)
            milestone = (
                MilestoneKind.OBLIGATION_REOPENED
                if ob and ob.get("reopen_count", 0) > 0 and ob.get("status") == ObligationStatus.OPEN.value
                else MilestoneKind.OBLIGATION_OPENED
            )
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=milestone,
                    at=at,
                    label="Follow-up obligation",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                )
            )
        elif link.member_kind == MemberKind.PATIENT_RESPONSE:
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.PATIENT_RESPONDED,
                    at=at,
                    label="Patient response",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                )
            )
        elif link.member_kind == MemberKind.FOLLOW_UP_RESULT:
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.RESULT_ARRIVED,
                    at=at,
                    label="Follow-up result",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                )
            )
        elif link.member_kind == MemberKind.IMPACT:
            milestones.append(
                TimelineEvent(
                    event_id=f"m-{link.link_id}",
                    milestone=MilestoneKind.OBLIGATION_REOPENED,
                    at=at,
                    label="Amendment impact",
                    why=why,
                    source_ref=src,
                    link_id=link.link_id,
                )
            )

    milestones.sort(key=lambda e: e.at)

    episode_closed = episode.status.value == "closed"
    visits = [
        {
            "encounter_id": vid,
            "status": encounter_status_by_id.get(vid, "unknown"),
            "visit_completed": encounter_status_by_id.get(vid) == "finished",
        }
        for vid in sorted(visit_ids)
    ]

    summary_parts: List[str] = []
    if visit_completed and open_obligations:
        summary_parts.append(
            "Visit(s) finished but episode follow-up remains open — distinct from episode closure."
        )
    elif episode_closed and not open_obligations:
        summary_parts.append("Episode closed with no open obligations.")
    elif unresolved:
        summary_parts.append("Unresolved association(s) require reviewer action.")

    return EpisodeTimeline(
        episode=episode,
        membership_revision=episode.membership_revision,
        milestones=milestones,
        open_obligations=open_obligations,
        unresolved_dependencies=unresolved,
        visits=visits,
        episode_closed=episode_closed,
        visit_completed_encounter_ids=visit_completed,
        narrative_summary=" ".join(summary_parts),
    )