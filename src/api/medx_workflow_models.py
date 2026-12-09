"""Pydantic models for MEDX workflow API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class WorkflowSeedRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)


class FindingReviewRequest(BaseModel):
    expected_revision_id: str = Field(..., min_length=8, max_length=64)
    decision: str = Field(..., pattern="^(accepted|corrected|deferred|needs_more_evidence)$")
    reason: Optional[str] = Field(default=None, max_length=2000)
    evidence_viewed: Optional[List[str]] = None


class WorkflowErrorResponse(BaseModel):
    error: str
    code: str