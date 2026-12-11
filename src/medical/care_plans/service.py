"""Care plan instantiation — templates, goals, and reminder-backed tasks."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import List, Optional  # noqa: TC003
from uuid import uuid4

from src.medical.care_plans.models import (
    CarePlanGoal,
    CarePlanRecord,
    CarePlanStatus,
    CarePlanTask,
    InstantiateCarePlanRequest,
)
from src.medical.care_plans.store import CarePlansStore
from src.medical.care_plans.templates import CarePlanTemplateError, get_template, list_templates
from src.medical.platform_hooks import append_audit, require_consent, schedule_notification, t


class CarePlansService:
    def __init__(self, *, store: Optional[CarePlansStore] = None) -> None:
        self._store = store or CarePlansStore()

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    @require_consent(category="clinical", purpose="care_coordination")
    def list_templates(self, *, principal, patient_ref: str = "synthetic") -> List[dict]:
        append_audit("care_plans", "templates_listed", {"count": len(list_templates())})
        _ = t("templates.heading", locale="en", domain="care_plans")
        return [
            {
                "template_key": tpl.template_key,
                "version": tpl.version,
                "approver_id": tpl.approver_id,
                "condition_label": tpl.condition_label,
                "goal_count": len(tpl.goals),
                "task_count": len(tpl.tasks),
            }
            for tpl in sorted(list_templates().values(), key=lambda x: x.template_key)
        ]

    @require_consent(category="clinical", purpose="care_coordination")
    def list_patient_plans(self, *, principal, patient_id: str, patient_ref: Optional[str] = None) -> List[CarePlanRecord]:
        _ = patient_ref or patient_id
        append_audit("care_plans", "patient_plans_listed", {"patient_id": patient_id})
        return self._store.list_for_patient(patient_id)

    def get_care_plan(
        self, *, principal, care_plan_id: str, patient_ref: str = "synthetic"
    ) -> Optional[CarePlanRecord]:
        _ = patient_ref
        append_audit("care_plans", "care_plan_fetched", {"care_plan_id": care_plan_id})
        return self._store.get(care_plan_id)

    @require_consent(category="clinical", purpose="care_coordination")
    def instantiate(
        self,
        *,
        principal,
        req: InstantiateCarePlanRequest,
        patient_id: Optional[str] = None,
    ) -> CarePlanRecord:
        _ = patient_id or req.patient_id
        try:
            tpl = get_template(req.template_key)
        except CarePlanTemplateError as exc:
            raise ValueError(str(exc)) from exc

        care_plan_id = f"cp-{uuid4().hex[:12]}"
        goals = [
            CarePlanGoal(
                goal_id=f"{care_plan_id}-{g.goal_id}",
                description=g.description,
                measure_code=g.measure_code,
                target_value=g.target_value,
                lifecycle_status=g.lifecycle_status,
            )
            for g in tpl.goals
        ]
        tasks: List[CarePlanTask] = []
        for raw_task in tpl.tasks:
            rule_id: Optional[str] = None
            if req.schedule_reminders and raw_task.schedule is not None:
                ref = schedule_notification(
                    patient_id=req.patient_id,
                    reminder_kind=raw_task.schedule.reminder_kind,
                    template_key=raw_task.schedule.template_key,
                    timezone=req.timezone,
                    rrule=raw_task.schedule.rrule,
                    fire_at=raw_task.schedule.fire_at,
                    channels=raw_task.schedule.channels,
                    language=req.language,
                    linked_resource={
                        "carePlan": care_plan_id,
                        "task": raw_task.task_id,
                    },
                    domain="care_plans",
                )
                rule_id = ref.rule_id
            tasks.append(
                CarePlanTask(
                    task_id=f"{care_plan_id}-{raw_task.task_id}",
                    title=raw_task.title,
                    schedule=raw_task.schedule,
                    reminder_rule_id=rule_id,
                )
            )

        record = CarePlanRecord(
            care_plan_id=care_plan_id,
            patient_id=req.patient_id,
            template_key=tpl.template_key,
            template_version=tpl.version,
            template_approver=tpl.approver_id,
            status=CarePlanStatus.ACTIVE,
            condition_label=tpl.condition_label,
            goals=goals,
            tasks=tasks,
            created_at=self._now_iso(),
        )
        self._store.save(record)
        append_audit(
            "care_plans",
            "care_plan_instantiated",
            {
                "care_plan_id": care_plan_id,
                "patient_id": req.patient_id,
                "template": tpl.stamp,
                "reminder_tasks": sum(1 for t in tasks if t.reminder_rule_id),
            },
        )
        return record


@lru_cache(maxsize=1)
def get_care_plans_service() -> CarePlansService:
    return CarePlansService(store=CarePlansStore(_db_path_override()))


def _db_path_override() -> str:
    return (os.environ.get("S3M_MEDX_CARE_PLANS_DB") or "").strip() or ":memory:"


def reset_care_plans_service_cache() -> None:
    if hasattr(get_care_plans_service, "cache_clear"):
        get_care_plans_service.cache_clear()
