"""Structural validation for Da Vinci PAS Claim/ClaimResponse bundles (fixture profiles)."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

PAS_CLAIM_PROFILE = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/davinci-pas-claim"
PAS_CLAIM_RESPONSE_PROFILE = (
    "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/davinci-pas-claim-response"
)


def validate_pas_bundle(bundle: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate synthetic PAS bundle against required fields for engineering fixtures."""
    errors: List[str] = []
    if bundle.get("resourceType") != "Bundle":
        errors.append("root resourceType must be Bundle")
    if bundle.get("type") not in ("collection", "transaction", "message"):
        errors.append("Bundle.type must be collection, transaction, or message")
    entries = bundle.get("entry") or []
    if not entries:
        errors.append("Bundle.entry required")
        return False, errors

    types_seen: set[str] = set()
    for idx, entry in enumerate(entries):
        res = (entry or {}).get("resource") or {}
        rtype = res.get("resourceType")
        if rtype:
            types_seen.add(rtype)
        if rtype == "Claim":
            errors.extend(_validate_claim(res, prefix=f"entry[{idx}].Claim"))
        if rtype == "ClaimResponse":
            errors.extend(_validate_claim_response(res, prefix=f"entry[{idx}].ClaimResponse"))

    if "Claim" not in types_seen:
        errors.append("PAS bundle must include a Claim resource")
    return len(errors) == 0, errors


def _validate_claim(claim: Dict[str, Any], *, prefix: str) -> List[str]:
    errors: List[str] = []
    meta = claim.get("meta") or {}
    profiles = meta.get("profile") or []
    if PAS_CLAIM_PROFILE not in profiles:
        errors.append(f"{prefix}.meta.profile must include davinci-pas Claim profile")
    if not claim.get("status"):
        errors.append(f"{prefix}.status required")
    if not claim.get("type"):
        errors.append(f"{prefix}.type required")
    if not claim.get("use"):
        errors.append(f"{prefix}.use required")
    patient = claim.get("patient") or {}
    if not patient.get("reference"):
        errors.append(f"{prefix}.patient.reference required")
    items = claim.get("item") or []
    if not items:
        errors.append(f"{prefix}.item required")
    return errors


def _validate_claim_response(response: Dict[str, Any], *, prefix: str) -> List[str]:
    errors: List[str] = []
    meta = response.get("meta") or {}
    profiles = meta.get("profile") or []
    if PAS_CLAIM_RESPONSE_PROFILE not in profiles:
        errors.append(f"{prefix}.meta.profile must include davinci-pas ClaimResponse profile")
    if not response.get("status"):
        errors.append(f"{prefix}.status required")
    if not response.get("type"):
        errors.append(f"{prefix}.type required")
    if not (response.get("request") or {}).get("reference"):
        errors.append(f"{prefix}.request.reference required")
    return errors
