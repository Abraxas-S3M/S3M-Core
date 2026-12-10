"""Task contracts for MEDX model gateway (radiology follow-up extraction)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

TASK_EXTRACT_IMAGING_FOLLOWUP = "extract_imaging_followup_recommendation"

OUTPUT_SCHEMA_VERSION = "s3m.medical.followup_extraction.v1"


@dataclass(frozen=True)
class ImagingFinding:
    finding_text: str
    body_site: str
    size_mm: Optional[float]
    recommended_action: str
    recommended_interval: Optional[str]
    guideline_cited: Optional[str]
    source_sentence: str
    source_char_span: List[int]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_text": self.finding_text,
            "body_site": self.body_site,
            "size_mm": self.size_mm,
            "recommended_action": self.recommended_action,
            "recommended_interval": self.recommended_interval,
            "guideline_cited": self.guideline_cited,
            "source_sentence": self.source_sentence,
            "source_char_span": list(self.source_char_span),
        }

    @staticmethod
    def from_dict(raw: Dict[str, Any]) -> ImagingFinding:
        span = raw.get("source_char_span") or [0, 0]
        if not isinstance(span, list) or len(span) != 2:
            span = [0, 0]
        size = raw.get("size_mm")
        return ImagingFinding(
            finding_text=str(raw.get("finding_text") or ""),
            body_site=str(raw.get("body_site") or "unknown"),
            size_mm=float(size) if size is not None and str(size).strip() != "" else None,
            recommended_action=str(raw.get("recommended_action") or ""),
            recommended_interval=(
                str(raw["recommended_interval"]) if raw.get("recommended_interval") is not None else None
            ),
            guideline_cited=str(raw["guideline_cited"]) if raw.get("guideline_cited") is not None else None,
            source_sentence=str(raw.get("source_sentence") or ""),
            source_char_span=[int(span[0]), int(span[1])],
        )


@dataclass(frozen=True)
class FollowUpExtractionInput:
    """FHIR DiagnosticReport conclusion or presentedForm plain text (synthetic eval only)."""

    report_text: str
    report_id: Optional[str] = None
    locale_hint: Optional[str] = None

    def validate(self) -> None:
        if not isinstance(self.report_text, str) or not self.report_text.strip():
            raise ValueError("report_text required")


@dataclass
class FollowUpExtractionOutput:
    findings: List[ImagingFinding] = field(default_factory=list)
    abstain: bool = False
    abstain_reason: Optional[str] = None
    schema_version: str = OUTPUT_SCHEMA_VERSION
    producer_id: Optional[str] = None
    citation_check_passed: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "findings": [f.to_dict() for f in self.findings],
            "abstain": self.abstain,
            "abstain_reason": self.abstain_reason,
            "producer_id": self.producer_id,
            "citation_check_passed": self.citation_check_passed,
        }

    @staticmethod
    def from_dict(raw: Dict[str, Any]) -> FollowUpExtractionOutput:
        findings_raw = raw.get("findings") or []
        findings = [ImagingFinding.from_dict(f) for f in findings_raw if isinstance(f, dict)]
        return FollowUpExtractionOutput(
            findings=findings,
            abstain=bool(raw.get("abstain")),
            abstain_reason=str(raw["abstain_reason"]) if raw.get("abstain_reason") is not None else None,
            schema_version=str(raw.get("schema_version") or OUTPUT_SCHEMA_VERSION),
            producer_id=str(raw["producer_id"]) if raw.get("producer_id") else None,
            citation_check_passed=bool(raw.get("citation_check_passed", True)),
        )


def empty_abstain(reason: str, *, producer_id: Optional[str] = None) -> FollowUpExtractionOutput:
    return FollowUpExtractionOutput(
        findings=[],
        abstain=True,
        abstain_reason=reason,
        producer_id=producer_id,
        citation_check_passed=True,
    )