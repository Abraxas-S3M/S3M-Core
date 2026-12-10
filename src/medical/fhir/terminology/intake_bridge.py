"""Apply terminology mapping after FHIR intake projection — originals already stored."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from src.medical.fhir.references import immutable_revision_key
from src.medical.fhir.terminology.fixtures import site_id_for_adapter
from src.medical.fhir.terminology.mapper import (
    extract_original_from_diagnostic_report,
    extract_original_from_observation,
    map_original_field,
)
from src.medical.fhir.terminology.models import DerivedFieldRepresentation
from src.medical.fhir.terminology.store import TerminologyMappingStore


def derive_from_intake_resource(
    *,
    resource: Mapping[str, Any],
    source_adapter_id: str,
    patient_binding_id: str,
    intake_key: str,
    release,
    store: TerminologyMappingStore,
) -> Optional[DerivedFieldRepresentation]:
    site_id = site_id_for_adapter(source_adapter_id, path_str=store.db_path if False else None)
    if not site_id:
        return None
    rtype = str(resource.get("resourceType") or "")
    if rtype not in {"Observation", "DiagnosticReport"}:
        return None
    meta = resource.get("meta") or {}
    vid = str(meta.get("versionId")) if isinstance(meta, dict) and meta.get("versionId") is not None else None
    rev_key = immutable_revision_key(rtype, str(resource.get("id") or ""), vid)
    if rtype == "Observation":
        original = extract_original_from_observation(resource)
    else:
        original = extract_original_from_diagnostic_report(resource)
    derived = map_original_field(
        revision_key=rev_key,
        resource_type=rtype,
        patient_binding_id=patient_binding_id,
        site_id=site_id,
        original=original,
        release=release,
        intake_key=intake_key,
    )
    effective = resource.get("effectiveDateTime") or resource.get("issued")
    if effective:
        derived.detail = {**derived.detail, "effective_at": str(effective)}
    store.upsert_derived(derived)
    return derived