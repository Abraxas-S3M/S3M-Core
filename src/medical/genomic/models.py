"""Synthetic germline report models — lab assertions stay separate from clinician review."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Dict, List, Optional

# Supported local fixture envelope for deterministic demos and pytest.
FIXTURE_FORMAT_VERSION = "medx.synthetic_germline_report.v1"

UNKNOWN_FIELD = "unknown"
UNREPORTED_FIELD = "unreported"


class AssertionLayer(StrEnum):
    """Separation of lab text vs external evidence vs internal clinician judgment."""

    LAB_INTERPRETATION = "lab_interpretation"
    EXTERNAL_EVIDENCE = "external_evidence"
    CLINICIAN_REVIEW = "clinician_review"


@dataclass(frozen=True)
class StatementCitation:
    """Points at an immutable passage inside the preserved original report."""

    passage_field: str
    start: int
    end: int
    offset_unit: str = "unicode_codepoint"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passage_field": self.passage_field,
            "start": self.start,
            "end": self.end,
            "offset_unit": self.offset_unit,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "StatementCitation":
        return cls(
            passage_field=str(raw.get("passage_field") or "original_report_text"),
            start=int(raw["start"]),
            end=int(raw["end"]),
            offset_unit=str(raw.get("offset_unit") or "unicode_codepoint"),
        )


@dataclass(frozen=True)
class VariantReferenceContext:
    """Reference assembly and transcript as supplied by the reporting laboratory."""

    reference_assembly: Optional[str]
    transcript_id: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "reference_assembly": _display_optional(self.reference_assembly),
            "transcript_id": _display_optional(self.transcript_id),
        }


def _display_optional(value: Optional[str]) -> str:
    if value is None or not str(value).strip():
        return UNREPORTED_FIELD
    return str(value).strip()


@dataclass(frozen=True)
class ReportedVariantIdentity:
    """Variant id exactly as printed on the synthetic laboratory report."""

    namespace: str
    reported_variant_id: str
    reference: VariantReferenceContext

    def to_dict(self) -> Dict[str, Any]:
        return {
            "namespace": self.namespace,
            "reported_variant_id": self.reported_variant_id,
            **self.reference.to_dict(),
        }


@dataclass(frozen=True)
class LabInterpretationFields:
    classification: str
    summary: str
    citations: tuple[StatementCitation, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "classification": self.classification,
            "summary": self.summary,
            "citations": [c.to_dict() for c in self.citations],
        }


@dataclass(frozen=True)
class GermlineReportPayload:
    """Normalized fields extracted from a fixture — original report bytes stay verbatim."""

    patient_id: str
    source_id: str
    source_namespace: str
    report_id: str
    upstream_version: str
    learned_at: str
    original_report_text: str
    variant: ReportedVariantIdentity
    lab_interpretation: LabInterpretationFields
    limitations: str
    amended: bool
    predecessor_upstream_version: Optional[str]
    delivery_id: str
    fhir_binding: Optional[Dict[str, str]] = None

    def to_storage_dict(self) -> Dict[str, Any]:
        return {
            "patient_id": self.patient_id,
            "source_id": self.source_id,
            "source_namespace": self.source_namespace,
            "report_id": self.report_id,
            "upstream_version": self.upstream_version,
            "learned_at": self.learned_at,
            "original_report_text": self.original_report_text,
            "variant": self.variant.to_dict(),
            "lab_interpretation": self.lab_interpretation.to_dict(),
            "limitations": self.limitations or UNREPORTED_FIELD,
            "amended": self.amended,
            "predecessor_upstream_version": self.predecessor_upstream_version,
            "delivery_id": self.delivery_id,
            "fhir_binding": self.fhir_binding or {},
        }


@dataclass(frozen=True)
class ClinicianReviewRecord:
    review_id: str
    report_revision_id: str
    patient_id: str
    reviewer_id: str
    recorded_at: str
    summary: str
    citations: tuple[StatementCitation, ...] = field(default_factory=tuple)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "layer": AssertionLayer.CLINICIAN_REVIEW.value,
            "review_id": self.review_id,
            "report_revision_id": self.report_revision_id,
            "patient_id": self.patient_id,
            "reviewer_id": self.reviewer_id,
            "recorded_at": self.recorded_at,
            "summary": self.summary,
            "citations": [c.to_dict() for c in self.citations],
        }


@dataclass(frozen=True)
class UnresolvedVariantEntry:
    """When identity matching lacks namespace or reference context."""

    entry_id: str
    patient_id: str
    source_id: str
    reported_variant_id: str
    missing_fields: tuple[str, ...]
    report_revision_id: str
    recorded_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "patient_id": self.patient_id,
            "source_id": self.source_id,
            "reported_variant_id": self.reported_variant_id,
            "missing_fields": list(self.missing_fields),
            "report_revision_id": self.report_revision_id,
            "recorded_at": self.recorded_at,
        }