"""Report records, facts, and release states."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.medical.research_lab.firewall import CareSurface, assert_care_safe_payload

DRAFT_NOTICE = "DRAFT — clinician review required"


class ReportKind(str, Enum):
    PATIENT_STATUS = "patient_status"
    CLINICIAN_PANEL = "clinician_panel"
    EXECUTIVE = "executive"


class ReportReleaseStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    RELEASED = "released"


class ReportFact(BaseModel):
    """Locale-neutral fact chip — bilingual renderers must expose the same fact keys."""

    fact_key: str
    value: str
    category: str
    is_new_clinical_finding: bool = False
    source_ref: str = ""

    @field_validator("source_ref")
    @classmethod
    def _block_research_lab_citations(cls, source_ref: str) -> str:
        if source_ref:
            assert_care_safe_payload({"source_ref": source_ref}, surface=CareSurface.REPORT)
        return source_ref


class ReportFactsBundle(BaseModel):
    facts: List[ReportFact] = Field(default_factory=list)

    def fact_map(self) -> Dict[str, str]:
        return {f.fact_key: f.value for f in self.facts}

    def has_new_clinical_findings(self) -> bool:
        return any(f.is_new_clinical_finding for f in self.facts)


class LocalizedReportSection(BaseModel):
    heading: str
    lines: List[str]


class LocalizedReport(BaseModel):
    locale: str
    title: str
    reading_level_note: str
    sections: List[LocalizedReportSection]
    fact_keys: List[str]
    draft_notice: str = DRAFT_NOTICE
    narrative_draft: Optional[str] = None
    narrative_citations: List[str] = Field(default_factory=list)


class StoredReport(BaseModel):
    report_id: str
    kind: ReportKind
    patient_id: Optional[str] = None
    cohort_key: Optional[str] = None
    release_status: ReportReleaseStatus
    created_at: str
    facts: ReportFactsBundle
    localized: Dict[str, LocalizedReport] = Field(default_factory=dict)
    html_en: str = ""
    html_ar: str = ""
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    suppressed_cells: List[str] = Field(default_factory=list)


class PatientStatusGenerateRequest(BaseModel):
    patient_id: str
    locale: str = "en"
    include_narrative_draft: bool = False


class ReportApprovalRequest(BaseModel):
    approver_id: str
    approval_note: str = ""


class ExecutiveReportRequest(BaseModel):
    cohort_key: str = "synthetic-cohort-a"
    unit_buckets: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Synthetic aggregate rows: {unit, condition, count}",
    )
