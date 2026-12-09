"""Structured claim types for deterministic MEDX evidence arbitration (Prompt 14 batch)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class MedxStructuredClaimType(str, Enum):
    """Agreed claim kinds for this arbitration batch — comparison keys include claim_type + subject."""

    MEASUREMENT_QUANTITY = "measurement_quantity"
    TEXT_INTERPRETATION = "text_interpretation"
    FOLLOW_UP_INTERVAL = "follow_up_interval"
    TEMPORAL_OBSERVATION = "temporal_observation"


class ClaimRelationship(str, Enum):
    """How two producer claims relate; never collapses to a single clinical truth automatically."""

    AGREEMENT = "agreement"
    SHARED_SOURCE = "shared_source"
    SUBSTANTIVE_DISAGREEMENT = "substantive_disagreement"
    INCOMPARABLE = "incomparable"
    MISSING_EVIDENCE = "missing_evidence"
    PRODUCER_ABSTENTION = "producer_abstention"


class ArbitrationDisclosureState(str, Enum):
    DRAFT = "draft"
    AUTHORIZED = "authorized"


@dataclass(frozen=True)
class EvidenceLocator:
    """Pin to source revision and optional passage locator for clinician review."""

    source_id: str
    source_revision_key: str
    resource_type: str
    resource_id: str
    path: str
    passage_field: Optional[str] = None
    span_start: Optional[int] = None
    span_end: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "source_revision_key": self.source_revision_key,
            "resource_type": self.resource_type,
            "resource_id": self.resource_id,
            "path": self.path,
            "passage_field": self.passage_field,
            "span_start": self.span_start,
            "span_end": self.span_end,
        }

    @staticmethod
    def from_dict(raw: Dict[str, Any]) -> "EvidenceLocator":
        return EvidenceLocator(
            source_id=str(raw.get("source_id") or ""),
            source_revision_key=str(raw.get("source_revision_key") or ""),
            resource_type=str(raw.get("resource_type") or ""),
            resource_id=str(raw.get("resource_id") or ""),
            path=str(raw.get("path") or ""),
            passage_field=raw.get("passage_field"),
            span_start=raw.get("span_start"),
            span_end=raw.get("span_end"),
        )


@dataclass
class StructuredClaim:
    """One auditable assertion bound to evidence; confidence is metadata only."""

    claim_id: str
    claim_type: MedxStructuredClaimType
    subject: str
    producer_id: str
    producer_version: str
    locator: EvidenceLocator
    assertion_text: str
    observed_value: Optional[Dict[str, Any]] = None
    interpretation: Optional[str] = None
    time_window: Optional[Dict[str, str]] = None
    method: Optional[str] = None
    assumptions: List[str] = field(default_factory=list)
    citations: List[str] = field(default_factory=list)
    confidence: Optional[float] = None
    abstained: bool = False
    abstention_reason: Optional[str] = None

    def grouping_key(self) -> str:
        return f"{self.claim_type.value}:{self.subject}"

    def underlying_source_key(self) -> str:
        return self.locator.source_revision_key

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "claim_type": self.claim_type.value,
            "subject": self.subject,
            "producer_id": self.producer_id,
            "producer_version": self.producer_version,
            "locator": self.locator.to_dict(),
            "assertion_text": self.assertion_text,
            "observed_value": self.observed_value,
            "interpretation": self.interpretation,
            "time_window": dict(self.time_window) if self.time_window else None,
            "method": self.method,
            "assumptions": list(self.assumptions),
            "citations": list(self.citations),
            "confidence": self.confidence,
            "abstained": self.abstained,
            "abstention_reason": self.abstention_reason,
        }

    @staticmethod
    def from_dict(raw: Dict[str, Any]) -> "StructuredClaim":
        ct = MedxStructuredClaimType(str(raw.get("claim_type") or "text_interpretation"))
        return StructuredClaim(
            claim_id=str(raw.get("claim_id") or ""),
            claim_type=ct,
            subject=str(raw.get("subject") or ""),
            producer_id=str(raw.get("producer_id") or ""),
            producer_version=str(raw.get("producer_version") or ""),
            locator=EvidenceLocator.from_dict(dict(raw.get("locator") or {})),
            assertion_text=str(raw.get("assertion_text") or ""),
            observed_value=raw.get("observed_value"),
            interpretation=raw.get("interpretation"),
            time_window=dict(raw["time_window"]) if raw.get("time_window") else None,
            method=raw.get("method"),
            assumptions=[str(x) for x in raw.get("assumptions") or []],
            citations=[str(x) for x in raw.get("citations") or []],
            confidence=float(raw["confidence"]) if raw.get("confidence") is not None else None,
            abstained=bool(raw.get("abstained")),
            abstention_reason=raw.get("abstention_reason"),
        )