"""Change-request models for models, prompt templates, and monitoring thresholds."""

from __future__ import annotations

from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

ChangeKind = Literal["model_version", "prompt_template", "monitoring_threshold"]


class ChangeRequestCreate(BaseModel):
    kind: ChangeKind
    target_ref: str = Field(..., min_length=1, max_length=256)
    description: str = Field(..., min_length=8, max_length=4000)
    manifest_path: Optional[str] = Field(default=None, max_length=512)
    prompt_template_id: Optional[str] = Field(default=None, max_length=128)


class ChangeRequestView(BaseModel):
    change_id: str
    kind: ChangeKind
    target_ref: str
    description: str
    status: str
    evaluation_ref: str = ""
    approval_record: Dict[str, Any] = Field(default_factory=dict)
