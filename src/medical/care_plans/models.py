"""FHIR-aligned CarePlan and Goal models for synthetic care coordination (MX-13)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


DRAFT_NOTICE = "DRAFT — clinician review required"


class CarePlanStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    COMPLETED = "completed"
    REVOKED = "revoked"


class GoalLifecycle(str, Enum):
    PROPOSED = "proposed"
    PLANNED = "planned"
    ACTIVE = "active"
    COMPLETED = "completed"


class CarePlanTaskSchedule(BaseModel):
    reminder_kind: str = Field(description="MX-08 reminder kind, e.g. medication or rpm")
    template_key: str
    rrule: Optional[str] = None
    fire_at: Optional[str] = None
    channels: List[str] = Field(default_factory=lambda: ["in_app"])


class CarePlanGoal(BaseModel):
    goal_id: str
    description: str
    measure_code: Optional[str] = None
    target_value: Optional[str] = None
    lifecycle_status: GoalLifecycle = GoalLifecycle.ACTIVE


class CarePlanTask(BaseModel):
    task_id: str
    title: str
    schedule: Optional[CarePlanTaskSchedule] = None
    reminder_rule_id: Optional[str] = None


class CarePlanRecord(BaseModel):
    care_plan_id: str
    patient_id: str
    template_key: str
    template_version: int
    template_approver: str
    status: CarePlanStatus = CarePlanStatus.ACTIVE
    condition_label: str
    resource_type: str = Field(default="CarePlan")
    intent: str = Field(default="plan")
    goals: List[CarePlanGoal] = Field(default_factory=list)
    tasks: List[CarePlanTask] = Field(default_factory=list)
    created_at: str
    draft_notice: str = Field(default=DRAFT_NOTICE)

    def to_fhir_bundle_entry(self) -> Dict[str, Any]:
        """Synthetic FHIR CarePlan + Goal resources for interchange demos."""
        goal_resources = [
            {
                "resourceType": "Goal",
                "id": g.goal_id,
                "lifecycleStatus": g.lifecycle_status.value,
                "description": {"text": g.description},
                "target": (
                    [{"measure": {"coding": [{"code": g.measure_code}]}, "detailString": g.target_value}]
                    if g.measure_code
                    else []
                ),
            }
            for g in self.goals
        ]
        care_plan = {
            "resourceType": "CarePlan",
            "id": self.care_plan_id,
            "status": self.status.value,
            "intent": self.intent,
            "title": self.condition_label,
            "subject": {"reference": f"Patient/{self.patient_id}"},
            "goal": [{"reference": f"Goal/{g.goal_id}"} for g in self.goals],
            "activity": [
                {
                    "detail": {
                        "status": "scheduled",
                        "description": t.title,
                        "extension": [
                            {"url": "s3m-medx/reminder-rule", "valueString": t.reminder_rule_id or ""},
                        ],
                    }
                }
                for t in self.tasks
            ],
            "extension": [
                {"url": "s3m-medx/draft-notice", "valueString": self.draft_notice},
                {"url": "s3m-medx/template", "valueString": f"{self.template_key}@{self.template_version}"},
            ],
        }
        return {"care_plan": care_plan, "goals": goal_resources}


class InstantiateCarePlanRequest(BaseModel):
    patient_id: str
    template_key: str
    schedule_reminders: bool = True
    timezone: str = "UTC"
    language: str = "en"


class CarePlanListResponse(BaseModel):
    patient_id: str
    care_plans: List[CarePlanRecord]
    synthetic: bool = True
