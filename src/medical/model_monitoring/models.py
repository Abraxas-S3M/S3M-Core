"""Pydantic models for monitoring API and synthetic clinician feedback."""

from __future__ import annotations

from typing import Any, Dict, List, Literal

from pydantic import BaseModel, Field

ClinicianAction = Literal["accept", "edit", "reject", "pending"]


class ModelMonitoringHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="model_monitoring")
    draft_notice: str = Field(default="DRAFT — clinician review required")


class RouteSuspensionState(BaseModel):
    model_id: str
    suspended: bool
    reason: str = ""
    suspended_at: str = ""
    reenabled_at: str = ""
    reenable_reason: str = ""
    reenabled_by: str = ""


class ClinicianFeedbackRequest(BaseModel):
    request_id: str = Field(..., min_length=1, max_length=128)
    model_id: str = Field(..., min_length=1, max_length=128)
    patient_ref: str = Field(default="synthetic", max_length=128)
    action: ClinicianAction
    notes: str = Field(default="", max_length=2000)


class ReenableRouteRequest(BaseModel):
    reason: str = Field(..., min_length=8, max_length=2000)


class ModelMetricsSummary(BaseModel):
    model_id: str
    task_id: str = ""
    sample_count: int = 0
    abstention_rate: float = 0.0
    citation_failure_rate: float = 0.0
    clinician_reject_rate: float = 0.0
    latency_p95_ms: float = 0.0
    population_stability_index: float = 0.0
    subgroup_slices: Dict[str, Any] = Field(default_factory=dict)
    thresholds_breached: List[str] = Field(default_factory=list)
    suspended: bool = False


class MonitoringDashboardResponse(BaseModel):
    draft_notice: str = "DRAFT — clinician review required"
    models: List[ModelMetricsSummary] = Field(default_factory=list)
    suspensions: List[RouteSuspensionState] = Field(default_factory=list)
