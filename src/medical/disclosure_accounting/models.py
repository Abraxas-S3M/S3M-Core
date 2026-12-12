"""Disclosure records — recipient, purpose, data classes (no PHI in SIEM exports)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, Field


class DisclosureKind(str, Enum):
    FHIR_WRITEBACK = "fhir_writeback"
    PAYER_PACKET = "payer_packet"
    RESEARCH_RELEASE = "research_release"
    EXPORT = "export"


class RecordDisclosureRequest(BaseModel):
    patient_ref: str = Field(min_length=1)
    tenant_id: str = "synthetic-tenant"
    kind: DisclosureKind
    recipient: str = Field(min_length=1, max_length=256)
    purpose: str = Field(min_length=1, max_length=256)
    data_classes: List[str] = Field(min_length=1)
    disclosed_at: str | None = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DisclosureRecord(BaseModel):
    disclosure_id: str
    patient_ref: str
    tenant_id: str
    kind: DisclosureKind
    recipient: str
    purpose: str
    data_classes: List[str]
    disclosed_at: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DisclosureReport(BaseModel):
    patient_ref: str
    tenant_id: str
    window_years: int = 6
    disclosures: List[DisclosureRecord]
    draft_notice: str = "DRAFT — clinician review required"
