"""Clinician-authored care plan templates (YAML) — versioned and approver-stamped."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml

from src.medical.care_plans.models import CarePlanGoal, CarePlanTask, CarePlanTaskSchedule, GoalLifecycle

_TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "configs" / "medical" / "care_plan_templates"


@dataclass(frozen=True)
class CarePlanTemplate:
    template_key: str
    version: int
    approver_id: str
    approved_at: str
    condition_label: str
    goals: List[CarePlanGoal]
    tasks: List[CarePlanTask]

    @property
    def stamp(self) -> str:
        return f"{self.template_key}@{self.version}"


class CarePlanTemplateError(Exception):
    """Invalid or unapproved template definition."""


def _parse_goal(raw: Dict[str, Any], index: int) -> CarePlanGoal:
    return CarePlanGoal(
        goal_id=str(raw.get("id") or f"goal-{index}"),
        description=str(raw["description"]),
        measure_code=raw.get("measure_code"),
        target_value=raw.get("target_value"),
        lifecycle_status=GoalLifecycle(str(raw.get("lifecycle_status", "active"))),
    )


def _parse_task(raw: Dict[str, Any], index: int) -> CarePlanTask:
    sched_raw = raw.get("schedule")
    schedule = None
    if isinstance(sched_raw, dict):
        schedule = CarePlanTaskSchedule(
            reminder_kind=str(sched_raw["reminder_kind"]),
            template_key=str(sched_raw["template_key"]),
            rrule=sched_raw.get("rrule"),
            fire_at=sched_raw.get("fire_at"),
            channels=list(sched_raw.get("channels") or ["in_app"]),
        )
    return CarePlanTask(
        task_id=str(raw.get("id") or f"task-{index}"),
        title=str(raw["title"]),
        schedule=schedule,
    )


def load_template(path: Path) -> CarePlanTemplate:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CarePlanTemplateError(f"template must be a mapping: {path}")
    key = str(data.get("template_key") or path.stem)
    version = int(data.get("version") or 0)
    approver = str(data.get("approver_id") or "")
    if not approver:
        raise CarePlanTemplateError(f"missing approver_id: {path}")
    approved_at = str(data.get("approved_at") or "")
    goals = [_parse_goal(g, i) for i, g in enumerate(data.get("goals") or [])]
    tasks = [_parse_task(t, i) for i, t in enumerate(data.get("tasks") or [])]
    return CarePlanTemplate(
        template_key=key,
        version=version,
        approver_id=approver,
        approved_at=approved_at,
        condition_label=str(data.get("condition_label") or key),
        goals=goals,
        tasks=tasks,
    )


@lru_cache(maxsize=1)
def list_templates() -> Dict[str, CarePlanTemplate]:
    if not _TEMPLATE_DIR.is_dir():
        return {}
    out: Dict[str, CarePlanTemplate] = {}
    for path in sorted(_TEMPLATE_DIR.glob("*.yaml")):
        tpl = load_template(path)
        existing = out.get(tpl.template_key)
        if existing is None or tpl.version > existing.version:
            out[tpl.template_key] = tpl
    return out


def get_template(template_key: str) -> CarePlanTemplate:
    tpl = list_templates().get(template_key)
    if tpl is None:
        raise CarePlanTemplateError(f"unknown care plan template: {template_key}")
    return tpl


def clear_template_cache() -> None:
    list_templates.cache_clear()
