"""Evidence citations for multimodal review — pins report spans to imaging entities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class EvidenceCheckpoint:
    """Visible review anchor: which study, report revision, and citation span are in scope."""

    checkpoint_id: str
    patient_id: str
    study_key: str
    report_revision_id: str
    cited_text: str
    span_start: int
    span_end: int
    finding_id: str
    evidence_seq: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "patient_id": self.patient_id,
            "study_key": self.study_key,
            "report_revision_id": self.report_revision_id,
            "cited_text": self.cited_text,
            "span_start": self.span_start,
            "span_end": self.span_end,
            "finding_id": self.finding_id,
            "evidence_seq": self.evidence_seq,
        }


@dataclass(frozen=True)
class ClinicianAnnotationRecord:
    annotation_id: str
    instance_key: str
    version: int
    author_actor_id: str
    label: str
    coordinates_json: str
    committed_at: str
    superseded_by: Optional[str]
    pinned_for_review_id: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "annotation_id": self.annotation_id,
            "instance_key": self.instance_key,
            "version": self.version,
            "author_actor_id": self.author_actor_id,
            "label": self.label,
            "coordinates_json": self.coordinates_json,
            "committed_at": self.committed_at,
            "superseded_by": self.superseded_by,
            "active": self.superseded_by is None,
        }


@dataclass(frozen=True)
class SpecialistInterpretationRecord:
    interpretation_id: str
    study_key: str
    author_actor_id: str
    body_text: str
    version: int
    committed_at: str
    report_revision_id: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "interpretation_id": self.interpretation_id,
            "study_key": self.study_key,
            "author_actor_id": self.author_actor_id,
            "body_text": self.body_text,
            "version": self.version,
            "committed_at": self.committed_at,
            "report_revision_id": self.report_revision_id,
        }


@dataclass(frozen=True)
class ReviewVersionPin:
    """Preserves which asset versions the clinician reviewed before supersession."""

    pin_id: str
    review_id: str
    report_revision_id: str
    study_version: int
    annotation_version: Optional[int]
    instance_version: Optional[int]
    reviewed_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pin_id": self.pin_id,
            "review_id": self.review_id,
            "report_revision_id": self.report_revision_id,
            "study_version": self.study_version,
            "annotation_version": self.annotation_version,
            "instance_version": self.instance_version,
            "reviewed_at": self.reviewed_at,
        }