"""Experiment specifications and persisted research outputs — never care-facing types."""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.medical.research_lab.constants import (
    DRAFT_NOTICE,
    EXPERIMENT_SCHEMA_VERSION,
    MANIFEST_SCHEMA_VERSION,
    MODULE_VERSION,
    OUTPUT_CLASSIFICATION,
    SYNTHETIC_LABEL,
)


class MolecularModelKind(str, Enum):
    CELLGEMMA = "cellgemma_e4b"
    SCGPT = "scgpt"
    BOLTZ = "boltz"


class ExperimentRunState(str, Enum):
    DRAFT = "draft"
    QUEUED = "queued"
    COMPLETED = "completed"
    FAILED = "failed"


class ExperimentSpec(BaseModel):
    """Immutable hypothesis experiment — synthetic dataset version and parameters only."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=EXPERIMENT_SCHEMA_VERSION)
    model_kind: MolecularModelKind
    dataset_version: str = Field(..., min_length=1, max_length=128)
    parameters: Dict[str, Any] = Field(default_factory=dict)
    synthetic_cohort_ref: str = Field(default="synthetic-scrna-cohort-v1", max_length=128)
    draft_notice: str = Field(default=DRAFT_NOTICE)

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class ReproducibilityManifest(BaseModel):
    """Pinned environment for repeating a completed experiment run."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=MANIFEST_SCHEMA_VERSION)
    module_version: str = Field(default=MODULE_VERSION)
    experiment_id: str
    run_id: str
    experiment_digest: str
    model_kind: MolecularModelKind
    dataset_version: str
    parameters: Dict[str, Any] = Field(default_factory=dict)
    runner_contract: Dict[str, Any] = Field(default_factory=dict)
    software_environment: Dict[str, str] = Field(default_factory=dict)
    output_classification: str = Field(default=OUTPUT_CLASSIFICATION)
    synthetic_non_identifying: bool = True
    job_result: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("synthetic_non_identifying")
    @classmethod
    def _must_be_synthetic(cls, value: bool) -> bool:
        if not value:
            raise ValueError("research_lab manifests must remain synthetic_non_identifying")
        return value

    def to_dict(self) -> Dict[str, Any]:
        row = self.model_dump(mode="json")
        row[SYNTHETIC_LABEL] = True
        return row

    def completeness_errors(self) -> List[str]:
        errors: List[str] = []
        required = (
            "experiment_id",
            "run_id",
            "experiment_digest",
            "dataset_version",
            "runner_contract",
            "software_environment",
            "job_result",
        )
        for key in required:
            if not getattr(self, key, None):
                errors.append(f"missing:{key}")
        if not self.runner_contract.get("network_policy"):
            errors.append("runner_contract.network_policy")
        if not self.software_environment.get("module_version"):
            errors.append("software_environment.module_version")
        if self.job_result.get("output_classification") != OUTPUT_CLASSIFICATION:
            errors.append("job_result.output_classification")
        return errors


class ResearchLabOutputRecord(BaseModel):
    """Stored output handle — exportable to researchers, blocked from care surfaces."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    output_id: str
    experiment_id: str
    run_id: str
    manifest: ReproducibilityManifest
    draft_notice: str = DRAFT_NOTICE

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "output_id": self.output_id,
            "experiment_id": self.experiment_id,
            "run_id": self.run_id,
            "classification": OUTPUT_CLASSIFICATION,
            "manifest": self.manifest.to_dict(),
            "draft_notice": self.draft_notice,
            "promotion_requires_validated_study_record": True,
        }


class ValidatedStudyRecord(BaseModel):
    """Separate promotion path — care may only consume hypotheses after human-validated study."""

    model_config = ConfigDict(extra="forbid")

    study_record_id: str
    source_output_id: str
    validated_by: str
    validated_at: str
    summary: str = Field(..., min_length=1, max_length=4096)
    still_draft_for_care: bool = True


class ResearchLabHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="research_lab")
    module_version: str = Field(default=MODULE_VERSION)
    draft_notice: str = Field(default=DRAFT_NOTICE)
