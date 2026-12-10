"""Load versioned synthetic department inbox fixture."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

_DEFAULT = Path(__file__).resolve().parents[4] / "configs" / "medical" / "medx_follow_up_department_v1.yaml"


@dataclass(frozen=True)
class CoverageShift:
    actor_id: str
    days_of_week: Tuple[int, ...]
    start_local: str
    end_local: str


@dataclass(frozen=True)
class CoverageSchedule:
    schedule_version: int
    effective_from: str
    timezone: str
    fallback_actor_id: str
    shifts: Tuple[CoverageShift, ...]
    holidays: Tuple[str, ...]
    unavailable_periods: Tuple[Dict[str, str], ...]


@dataclass(frozen=True)
class EscalationMilestonePolicy:
    milestone_id: str
    hours_before_due: Optional[int]
    hours_after_due: Optional[int]
    urgency_label: str


@dataclass(frozen=True)
class TeamGrantRecord:
    grant_id: str
    team_id: str
    subject_actor_ids: Tuple[str, ...]
    effective_from: str
    effective_until: str


@dataclass(frozen=True)
class DepartmentInboxPolicy:
    department_id: str
    department_name: str
    responsible_team_id: str
    primary_reviewer_actor_id: str
    tenant_id: str
    follow_up_policy_id: str
    follow_up_policy_version: int
    team_members: Tuple[str, ...]
    team_grants: Tuple[TeamGrantRecord, ...]
    coverage_schedules: Tuple[CoverageSchedule, ...]
    referral_teams: Dict[str, Tuple[str, ...]]
    escalation_milestones: Tuple[EscalationMilestonePolicy, ...]
    authorized_urgency_sources: Tuple[str, ...]
    raw: Dict[str, Any]

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "DepartmentInboxPolicy":
        policy_path = path or _DEFAULT
        with open(policy_path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise ValueError("department inbox policy must be a mapping")

        schedules: List[CoverageSchedule] = []
        for block in raw.get("coverage_schedules") or []:
            shifts = tuple(
                CoverageShift(
                    actor_id=str(s["actor_id"]),
                    days_of_week=tuple(int(d) for d in (s.get("days_of_week") or [])),
                    start_local=str(s["start_local"]),
                    end_local=str(s["end_local"]),
                )
                for s in (block.get("shifts") or [])
            )
            holidays = tuple(str(h.get("date_local", "")) for h in (block.get("holidays") or []))
            unavailable = tuple(dict(p) for p in (block.get("unavailable_periods") or []))
            schedules.append(
                CoverageSchedule(
                    schedule_version=int(block["schedule_version"]),
                    effective_from=str(block["effective_from"]),
                    timezone=str(block["timezone"]),
                    fallback_actor_id=str(block["fallback_actor_id"]),
                    shifts=shifts,
                    holidays=holidays,
                    unavailable_periods=unavailable,
                )
            )

        grants = tuple(
            TeamGrantRecord(
                grant_id=str(g["grant_id"]),
                team_id=str(g["team_id"]),
                subject_actor_ids=tuple(str(a) for a in (g.get("subject_actor_ids") or [])),
                effective_from=str(g.get("effective_from", "1970-01-01T00:00:00+00:00")),
                effective_until=str(g.get("effective_until", "2099-01-01T00:00:00+00:00")),
            )
            for g in (raw.get("team_grants") or [])
        )

        milestones: List[EscalationMilestonePolicy] = []
        esc = raw.get("escalation") or {}
        for m in esc.get("milestones") or []:
            milestones.append(
                EscalationMilestonePolicy(
                    milestone_id=str(m["milestone_id"]),
                    hours_before_due=int(m["hours_before_due"]) if m.get("hours_before_due") is not None else None,
                    hours_after_due=int(m["hours_after_due"]) if m.get("hours_after_due") is not None else None,
                    urgency_label=str(m.get("urgency_label", m["milestone_id"])),
                )
            )

        referral_map: Dict[str, Tuple[str, ...]] = {}
        for rt in raw.get("referral_teams") or []:
            referral_map[str(rt["team_id"])] = tuple(str(m) for m in (rt.get("members") or []))

        return cls(
            department_id=str(raw["department_id"]),
            department_name=str(raw.get("department_name", "")),
            responsible_team_id=str(raw["responsible_team_id"]),
            primary_reviewer_actor_id=str(raw["primary_reviewer_actor_id"]),
            tenant_id=str(raw["tenant_id"]),
            follow_up_policy_id=str(raw["follow_up_policy_id"]),
            follow_up_policy_version=int(raw["follow_up_policy_version"]),
            team_members=tuple(str(m) for m in (raw.get("team_members") or [])),
            team_grants=grants,
            coverage_schedules=tuple(schedules),
            referral_teams=referral_map,
            escalation_milestones=tuple(milestones),
            authorized_urgency_sources=tuple(str(s) for s in (raw.get("authorized_urgency_sources") or [])),
            raw=raw,
        )