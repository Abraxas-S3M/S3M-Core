"""Pydantic models for personal health signature and diagnostic differential (MX-20)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

DRAFT_NOTICE = "DRAFT — clinician review required"
DECISION_SUPPORT_LABEL = "Decision support, not a diagnosis"


class SourceFactRef(BaseModel):
    """Provenance pointer into Evidence Twin feeds or domain stores — never free-text PHI."""

    fact_id: str = Field(..., min_length=1, max_length=256)
    domain: str = Field(..., min_length=1, max_length=64)
    resource_type: str = Field(default="Fact", max_length=64)
    detail: str = Field(default="", max_length=512)


class SignatureSection(BaseModel):
    section_key: str
    summary: str
    source_facts: List[SourceFactRef] = Field(default_factory=list)
    payload: Dict[str, Any] = Field(default_factory=dict)


class PersonalHealthSignature(BaseModel):
    patient_id: str
    assembled_at: str
    draft_notice: str = DRAFT_NOTICE
    integration_gaps: List[str] = Field(default_factory=list)
    sections: List[SignatureSection] = Field(default_factory=list)


class DifferentialDxRow(BaseModel):
    dx_id: str
    probability: float
    contributions: List[str] = Field(default_factory=list)


class NextBestTestRow(BaseModel):
    test_id: str
    expected_information_gain_bits: float


class FindingProvenance(BaseModel):
    finding_id: str
    present: Optional[bool] = None
    source_facts: List[SourceFactRef] = Field(default_factory=list)


class NumericDifferentialSnapshot(BaseModel):
    """Immutable R4 output — narrative drafts must not alter this structure."""

    table_id: str
    table_version: str
    other_mass: float
    conditional_independence_assumption: bool
    differential: List[DifferentialDxRow]
    next_best_tests: List[NextBestTestRow]
    missing_findings: List[str] = Field(default_factory=list)
    digest: str


class PersonalizedDiagnosticProfile(BaseModel):
    patient_id: str
    draft_notice: str = DRAFT_NOTICE
    decision_support_label: str = DECISION_SUPPORT_LABEL
    numeric: NumericDifferentialSnapshot
    finding_provenance: List[FindingProvenance] = Field(default_factory=list)
    narrative_draft: Optional[str] = None
    inference_used: bool = False


class DifferentialRequest(BaseModel):
    table_id: str = Field(default="synthetic_respiratory_v1", min_length=1, max_length=128)
    findings: Dict[str, Optional[bool]] = Field(default_factory=dict)
    finding_provenance: Dict[str, List[SourceFactRef]] = Field(default_factory=dict)
    request_narrative: bool = False
