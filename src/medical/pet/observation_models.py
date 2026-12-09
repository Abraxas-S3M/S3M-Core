"""Versioned numeric Observation rows for PET — FHIR-aligned, audit-friendly."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional


class ObservationLifecycle(str, Enum):
    """Maps FHIR Observation.status and PET withdrawal semantics."""

    FINAL = "final"
    CORRECTED = "corrected"
    AMENDED = "amended"
    ENTERED_IN_ERROR = "entered-in-error"
    WITHDRAWN = "withdrawn"


class ExclusionReason(str, Enum):
    DUPLICATE_CROSS_FEED = "duplicate_cross_feed"
    DUPLICATE_SAME_SOURCE = "duplicate_same_source"
    WITHDRAWN = "withdrawn"
    ENTERED_IN_ERROR = "entered_in_error"
    SOURCE_GRANT_DENIED = "source_grant_denied"
    AFTER_CHECKPOINT = "after_checkpoint"
    INCOMPATIBLE_UNIT = "incompatible_unit"
    INCOMPATIBLE_CODE = "incompatible_code"
    INCOMPATIBLE_METHOD = "incompatible_method"
    MISSING_VALUE = "missing_value"
    PATIENT_REPORTED_UNREVIEWED = "patient_reported_unreviewed"


@dataclass(frozen=True)
class VersionedNumericObservation:
    """One immutable revision of a numeric lab Observation."""

    revision_id: str
    observation_key: str
    patient_id: str
    source_id: str
    source_revision_number: int
    loinc_code: str
    display: str
    value: Decimal
    unit: str
    method_code: Optional[str]
    device_id: Optional[str]
    effective_at: str
    received_at: str
    lifecycle: ObservationLifecycle
    predecessor_revision_id: Optional[str]
    unit_conversion: Optional[Dict[str, Any]] = None
    fhir_resource_id: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_evidence_dict(self) -> Dict[str, Any]:
        """Evidence panel payload for chart drill-down."""
        return {
            "revision_id": self.revision_id,
            "observation_key": self.observation_key,
            "source_id": self.source_id,
            "source_revision_number": self.source_revision_number,
            "loinc_code": self.loinc_code,
            "display": self.display,
            "value": str(self.value),
            "unit": self.unit,
            "method_code": self.method_code,
            "device_id": self.device_id,
            "effective_at": self.effective_at,
            "received_at": self.received_at,
            "lifecycle": self.lifecycle.value,
            "unit_conversion": self.unit_conversion,
            "fhir_resource_id": self.fhir_resource_id,
        }


@dataclass(frozen=True)
class EligibilityDecision:
    observation: VersionedNumericObservation
    included: bool
    reason: Optional[ExclusionReason] = None
    detail: Optional[str] = None