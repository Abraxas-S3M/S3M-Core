"""Load recorded episode milestones and workflow artifacts from Prompts 52–55 fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from src.medical.imaging_operational.constants import PROMPT_PROVENANCE, RECORDED_EPISODES_FIXTURE
from src.medical.imaging_operational.models import (
    EpisodeMilestone,
    EpisodeReferral,
    OperationalEpisode,
    OwnershipEvent,
    PatientExchange,
    VerifiedClosureEvidence,
    WorkflowTransitionRecord,
)


def load_recorded_episodes_fixture(path: Path | None = None) -> List[OperationalEpisode]:
    p = path or RECORDED_EPISODES_FIXTURE
    if not p.is_file():
        raise FileNotFoundError(f"recorded episodes fixture missing: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    episodes_raw = data.get("episodes") or []
    provenance = str(data.get("provenance") or PROMPT_PROVENANCE)
    return [parse_episode_dict(ep, default_provenance=provenance) for ep in episodes_raw]


def parse_episode_dict(data: Dict[str, Any], *, default_provenance: str = PROMPT_PROVENANCE) -> OperationalEpisode:
    milestones = [
        EpisodeMilestone(
            kind=str(m["kind"]),
            occurred_at=str(m["occurred_at"]),
            recorded_at=str(m.get("recorded_at") or m["occurred_at"]),
        )
        for m in (data.get("milestones") or [])
    ]
    referrals = [
        EpisodeReferral(
            referral_id=str(r["referral_id"]),
            from_team_id=str(r["from_team_id"]),
            to_team_id=str(r["to_team_id"]),
            proposed_at=str(r["proposed_at"]),
            accepted_at=r.get("accepted_at"),
            cancelled_at=r.get("cancelled_at"),
        )
        for r in (data.get("referrals") or [])
    ]
    ownership = [
        OwnershipEvent(
            from_owner_id=str(o["from_owner_id"]),
            to_owner_id=str(o["to_owner_id"]),
            occurred_at=str(o["occurred_at"]),
            reason=str(o.get("reason") or ""),
        )
        for o in (data.get("ownership_events") or [])
    ]
    exchanges = [
        PatientExchange(
            exchange_id=str(x["exchange_id"]),
            direction=str(x["direction"]),
            occurred_at=str(x["occurred_at"]),
            reviewed_at=x.get("reviewed_at"),
        )
        for x in (data.get("patient_exchanges") or [])
    ]
    closures = [
        VerifiedClosureEvidence(
            evidence_id=str(c["evidence_id"]),
            verified_at=str(c["verified_at"]),
            invalidated_at=c.get("invalidated_at"),
        )
        for c in (data.get("closure_evidence") or [])
    ]
    transitions = [
        WorkflowTransitionRecord(
            transition_id=str(t["transition_id"]),
            action=str(t["action"]),
            occurred_at=str(t["occurred_at"]),
            actor_id=str(t.get("actor_id") or ""),
            phase=str(t.get("phase") or "elapsed_workflow"),
            elapsed_workflow_ms=int(t.get("elapsed_workflow_ms") or 0),
            wait_intake_ms=int(t.get("wait_intake_ms") or 0),
            wait_recovery_ms=int(t.get("wait_recovery_ms") or 0),
            paused=bool(t.get("paused")),
        )
        for t in (data.get("transitions") or [])
    ]
    return OperationalEpisode(
        episode_id=str(data["episode_id"]),
        service_line_id=str(data["service_line_id"]),
        patient_ref=str(data["patient_ref"]),
        logical_obligation_key=str(data["logical_obligation_key"]),
        care_team_id=str(data["care_team_id"]),
        accountable_owner_id=str(data.get("accountable_owner_id") or ""),
        status=str(data.get("status") or "open"),
        due_at=str(data.get("due_at") or ""),
        opened_at=str(data.get("opened_at") or ""),
        snapshot_at=str(data.get("snapshot_at") or ""),
        milestones=milestones,
        referrals=referrals,
        ownership_events=ownership,
        patient_exchanges=exchanges,
        closure_evidence=closures,
        transitions=transitions,
        coverage_gaps=list(data.get("coverage_gaps") or []),
        provenance=str(data.get("provenance") or default_provenance),
    )