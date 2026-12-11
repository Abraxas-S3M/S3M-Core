"""Pydantic models for medication and supplement reconciliation (MX-14)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.medical.med_rec.constants import DRAFT_NOTICE

ReconcileActionKind = Literal[
    "accept_proposal",
    "remove_canonical",
    "resolve_discrepancy",
    "refresh_sources",
]


class MedRecHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="med_rec")
    draft_notice: str = Field(default=DRAFT_NOTICE)


class IngestSourcesRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    ehr_medications: List[Dict[str, Any]] = Field(default_factory=list)
    pharmacy_dispenses: List[Dict[str, Any]] = Field(default_factory=list)
    include_patient_supplements: bool = Field(default=True)


class ReconcileActionRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    action: ReconcileActionKind
    proposal_id: Optional[str] = None
    canonical_entry_id: Optional[str] = None
    discrepancy_id: Optional[str] = None
    resolution_note: str = Field(default="", max_length=2000)
    clinician_display_name: str = Field(default="synthetic-clinician", max_length=128)


class CanonicalMedicationEntry(BaseModel):
    entry_id: str
    patient_id: str
    display_name: str
    rxcui: Optional[str] = None
    is_supplement: bool = False
    ingredients: List[Dict[str, Any]] = Field(default_factory=list)
    dose_text: Optional[str] = None
    sources: List[str] = Field(default_factory=list)
    proposal_id: Optional[str] = None
    clinician_approved_at: str
    clinician_display_name: str
    draft_notice: str = Field(default=DRAFT_NOTICE)


class ReconciliationView(BaseModel):
    patient_id: str
    proposed_medications: List[Dict[str, Any]] = Field(default_factory=list)
    discrepancies: List[Dict[str, Any]] = Field(default_factory=list)
    merge_events: List[Dict[str, Any]] = Field(default_factory=list)
    canonical_medications: List[CanonicalMedicationEntry] = Field(default_factory=list)
    interaction_screen_items: List[str] = Field(default_factory=list)
    treatment_route_score_feed: Dict[str, Any] = Field(default_factory=dict)
    draft_notice: str = Field(default=DRAFT_NOTICE)
