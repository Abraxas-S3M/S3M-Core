"""FHIR patient identity resolution before clinical resource commit — synthetic MPI gate."""

from __future__ import annotations

import hashlib
from typing import Any, Dict, Mapping, Optional

from src.medical.fhir.intake import source_namespace_for
from src.medical.pet.identity_binding.service import PatientIdentityBindingService
from src.medical.pet.principal import MedxPrincipal


def _hash_fragment(value: str) -> str:
    return hashlib.sha256(value.strip().lower().encode()).hexdigest()[:16]


def assigning_authority_from_patient(patient: Mapping[str, Any], *, source_adapter_id: str) -> str:
    identifiers = patient.get("identifier") or []
    if isinstance(identifiers, list):
        for ident in identifiers:
            if not isinstance(ident, dict):
                continue
            system = str(ident.get("system") or "")
            if system and "assigning" in system.lower():
                return system
            if system:
                return system
    return f"urn:medx:default-authority:{source_adapter_id}"


def identity_evidence_from_patient(patient: Mapping[str, Any]) -> Dict[str, Any]:
    names = patient.get("name") or []
    given = ""
    family = ""
    if isinstance(names, list) and names:
        block = names[0] if isinstance(names[0], dict) else {}
        family = str(block.get("family") or "")
        given_list = block.get("given") or []
        if isinstance(given_list, list) and given_list:
            given = str(given_list[0])
    return {
        "given_name_hash": _hash_fragment(given or "unknown-given"),
        "family_name_hash": _hash_fragment(family or "unknown-family"),
        "birth_date": str(patient.get("birthDate") or ""),
        "sex": str(patient.get("gender") or ""),
    }


def resolve_fhir_patient_identity(
    *,
    envelope: Mapping[str, Any],
    patient_resource: Mapping[str, Any],
    principal: MedxPrincipal,
    identity_service: PatientIdentityBindingService,
    synthetic_tenant_id: str,
) -> Dict[str, Any]:
    """
    Map envelope patient_binding_id + Patient identifiers to an internal key.
    Returns pending_identity when demographic evidence is insufficient for auto-confirm.
    """
    source_adapter_id = str(envelope.get("source_adapter_id") or "")
    proposed = str(envelope.get("patient_binding_id") or patient_resource.get("id") or "")
    authority = assigning_authority_from_patient(patient_resource, source_adapter_id=source_adapter_id)
    ns = source_namespace_for(source_adapter_id)
    evidence = identity_evidence_from_patient(patient_resource)
    principal_tenant = MedxPrincipal(
        tenant_id=synthetic_tenant_id,
        actor_id=principal.actor_id,
        allowed_patient_ids=principal.allowed_patient_ids,
        role=principal.role,
    )
    return identity_service.resolve_for_intake(
        principal_tenant,
        identity_key={
            "tenant_id": synthetic_tenant_id,
            "assigning_authority": authority,
            "source_namespace": ns,
            "source_identifier": proposed,
        },
        proposed_internal_patient_id=proposed,
        evidence=evidence,
        intake_key=str(envelope.get("import_idempotency_key") or ""),
        source_adapter_id=source_adapter_id,
    )