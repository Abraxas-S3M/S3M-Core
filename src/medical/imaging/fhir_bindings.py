"""Persisted FHIR resource bindings for synthetic imaging — read-only staging references."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class FhirResourceBinding:
    binding_id: str
    patient_id: str
    resource_type: str
    fhir_id: str
    fhir_version_id: Optional[str]
    local_entity_key: str
    source_system: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "binding_id": self.binding_id,
            "patient_id": self.patient_id,
            "resource_type": self.resource_type,
            "fhir_id": self.fhir_id,
            "fhir_version_id": self.fhir_version_id,
            "local_entity_key": self.local_entity_key,
            "source_system": self.source_system,
        }


def imaging_study_binding(
    *,
    binding_id: str,
    patient_id: str,
    study_key: str,
    source_system: str,
    fhir_id: str,
    fhir_version_id: str = "1",
) -> FhirResourceBinding:
    return FhirResourceBinding(
        binding_id=binding_id,
        patient_id=patient_id,
        resource_type="ImagingStudy",
        fhir_id=fhir_id,
        fhir_version_id=fhir_version_id,
        local_entity_key=study_key,
        source_system=source_system,
    )


def diagnostic_report_binding(
    *,
    binding_id: str,
    patient_id: str,
    report_revision_id: str,
    source_system: str,
    fhir_id: str,
    fhir_version_id: str,
) -> FhirResourceBinding:
    return FhirResourceBinding(
        binding_id=binding_id,
        patient_id=patient_id,
        resource_type="DiagnosticReport",
        fhir_id=fhir_id,
        fhir_version_id=fhir_version_id,
        local_entity_key=report_revision_id,
        source_system=source_system,
    )


def bindings_for_entity(bindings: List[FhirResourceBinding], local_entity_key: str) -> List[Dict[str, Any]]:
    return [b.to_dict() for b in bindings if b.local_entity_key == local_entity_key]