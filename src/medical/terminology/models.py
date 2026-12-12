"""Concept records returned by TerminologyService — reference data only."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

DRAFT_NOTICE = "DRAFT — clinician review required"


class ConceptProvenance(BaseModel):
    source_id: str
    record_id: str
    url: str
    retrieved_at: str
    source_version: str
    licence: str
    content_sha256: str


class Concept(BaseModel):
    system: str
    code: str
    display: str
    synonyms: List[str] = Field(default_factory=list)
    source_version: str = ""
    licence: str = ""
    provenance: Optional[ConceptProvenance] = None
    draft_notice: str = DRAFT_NOTICE

    def to_fhir_coding(self) -> Dict[str, Any]:
        return {
            "system": self.system,
            "code": self.code,
            "display": self.display,
        }


class TranslateResult(BaseModel):
    source: Concept
    targets: List[Concept] = Field(default_factory=list)
    ambiguous: bool = False
    draft_notice: str = DRAFT_NOTICE


class SystemStaleness(BaseModel):
    system: str
    source_id: str
    stale: bool
    reason: str
    pack_version: Optional[str] = None
    fixture_only: bool = False


class TerminologyStatus(BaseModel):
    offline_mode: bool
    live_egress_enabled: bool
    systems: List[SystemStaleness] = Field(default_factory=list)
    draft_notice: str = DRAFT_NOTICE
