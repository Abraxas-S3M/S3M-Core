"""NPHIES adapter contract — eligibility, prior authorization, and claim message bundles."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Tuple

from src.medical.payer.nphies.profiles import (
    NPHIES_CLAIM_REQUEST_PROFILE,
    NPHIES_CLAIM_RESPONSE_PROFILE,
    NPHIES_ELIGIBILITY_REQUEST_PROFILE,
    NPHIES_ELIGIBILITY_RESPONSE_PROFILE,
    NPHIES_MESSAGE_HEADER_PROFILE,
    NPHIES_PRIOR_AUTH_REQUEST_PROFILE,
    NPHIES_PRIOR_AUTH_RESPONSE_PROFILE,
)
from src.medical.payer.safeguard import _DRAFT_NOTICE, reject_adverse_coverage_text

MEDX_NPHIES_SYSTEM = "https://medx.abraxas.local/nphies"


def build_message_bundle(
    *,
    event_code: str,
    focus_resource: Dict[str, Any],
    destination: str = "nphies-sandbox-synthetic",
) -> Dict[str, Any]:
    """Wrap a focus resource in an NPHIES Message bundle with MessageHeader."""
    header_id = f"nh-{uuid.uuid4().hex[:12]}"
    focus_id = focus_resource.get("id") or f"focus-{uuid.uuid4().hex[:8]}"
    focus_resource = {**focus_resource, "id": focus_id}
    header = {
        "resourceType": "MessageHeader",
        "id": header_id,
        "meta": {"profile": [NPHIES_MESSAGE_HEADER_PROFILE]},
        "eventCoding": {
            "system": f"{MEDX_NPHIES_SYSTEM}/message-events",
            "code": event_code,
        },
        "destination": [{"endpoint": destination, "receiver": {"reference": "Organization/nphies-stub"}}],
        "sender": {"reference": "Organization/medx-provider-synthetic"},
        "focus": [{"reference": f"{focus_resource['resourceType']}/{focus_id}"}],
        "source": {"endpoint": f"{MEDX_NPHIES_SYSTEM}/adapter"},
    }
    return {
        "resourceType": "Bundle",
        "type": "message",
        "timestamp": "2024-06-15T12:00:00Z",
        "entry": [{"resource": header}, {"resource": focus_resource}],
    }


def eligibility_request(*, patient_ref: str, payer_ref: str = "CoverageEligibilityRequest/payer") -> Dict[str, Any]:
    """Synthetic NPHIES eligibility inquiry — documents benefit verification prep only."""
    resource = {
        "resourceType": "CoverageEligibilityRequest",
        "meta": {"profile": [NPHIES_ELIGIBILITY_REQUEST_PROFILE]},
        "status": "active",
        "purpose": ["benefits"],
        "patient": {"reference": patient_ref},
        "insurer": {"reference": payer_ref},
        "created": "2024-06-15",
        "extension": [
            {
                "url": f"{MEDX_NPHIES_SYSTEM}/draft-notice",
                "valueString": _DRAFT_NOTICE,
            }
        ],
    }
    return build_message_bundle(event_code="eligibility-request", focus_resource=resource)


def eligibility_response(*, request_id: str) -> Dict[str, Any]:
    resource = {
        "resourceType": "CoverageEligibilityResponse",
        "meta": {"profile": [NPHIES_ELIGIBILITY_RESPONSE_PROFILE]},
        "status": "active",
        "purpose": ["benefits"],
        "patient": {"reference": "Patient/synthetic"},
        "request": {"reference": f"CoverageEligibilityRequest/{request_id}"},
        "outcome": "complete",
        "disposition": f"Synthetic sandbox eligibility documentation only. {_DRAFT_NOTICE}.",
        "insurer": {"reference": "Organization/nphies-payer-stub"},
    }
    reject_adverse_coverage_text(resource["disposition"])
    return build_message_bundle(event_code="eligibility-response", focus_resource=resource)


def prior_authorization_request(
    *,
    patient_ref: str,
    item_code: str,
    item_display: str,
) -> Dict[str, Any]:
    reject_adverse_coverage_text(item_display)
    resource = {
        "resourceType": "Claim",
        "meta": {"profile": [NPHIES_PRIOR_AUTH_REQUEST_PROFILE]},
        "status": "active",
        "type": {"coding": [{"system": MEDX_NPHIES_SYSTEM, "code": "prior-auth"}]},
        "use": "preauthorization",
        "patient": {"reference": patient_ref},
        "created": "2024-06-15",
        "item": [
            {
                "sequence": 1,
                "productOrService": {"coding": [{"code": item_code, "display": item_display}]},
            }
        ],
    }
    return build_message_bundle(event_code="prior-auth-request", focus_resource=resource)


def prior_authorization_response(*, claim_id: str) -> Dict[str, Any]:
    resource = {
        "resourceType": "ClaimResponse",
        "meta": {"profile": [NPHIES_PRIOR_AUTH_RESPONSE_PROFILE]},
        "status": "active",
        "type": {"coding": [{"system": MEDX_NPHIES_SYSTEM, "code": "prior-auth"}]},
        "use": "preauthorization",
        "patient": {"reference": "Patient/synthetic"},
        "request": {"reference": f"Claim/{claim_id}"},
        "outcome": "queued",
        "disposition": f"Received for payer review (synthetic). {_DRAFT_NOTICE}.",
    }
    reject_adverse_coverage_text(resource["disposition"])
    return build_message_bundle(event_code="prior-auth-response", focus_resource=resource)


def claim_request(*, patient_ref: str, item_code: str) -> Dict[str, Any]:
    resource = {
        "resourceType": "Claim",
        "meta": {"profile": [NPHIES_CLAIM_REQUEST_PROFILE]},
        "status": "active",
        "type": {"coding": [{"code": "professional"}]},
        "use": "claim",
        "patient": {"reference": patient_ref},
        "created": "2024-06-15",
        "item": [{"sequence": 1, "productOrService": {"coding": [{"code": item_code}]}}],
    }
    return build_message_bundle(event_code="claim-request", focus_resource=resource)


def claim_response(*, claim_id: str) -> Dict[str, Any]:
    resource = {
        "resourceType": "ClaimResponse",
        "meta": {"profile": [NPHIES_CLAIM_RESPONSE_PROFILE]},
        "status": "active",
        "type": {"coding": [{"code": "professional"}]},
        "use": "claim",
        "patient": {"reference": "Patient/synthetic"},
        "request": {"reference": f"Claim/{claim_id}"},
        "outcome": "queued",
        "disposition": f"Claim received (synthetic). {_DRAFT_NOTICE}.",
    }
    reject_adverse_coverage_text(resource["disposition"])
    return build_message_bundle(event_code="claim-response", focus_resource=resource)


def validate_nphies_message(bundle: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Structural checks for NPHIES message bundles used in tests."""
    errors: List[str] = []
    if bundle.get("resourceType") != "Bundle":
        errors.append("root must be Bundle")
    if bundle.get("type") != "message":
        errors.append("NPHIES adapter bundles must be type message")
    entries = bundle.get("entry") or []
    if len(entries) < 2:
        errors.append("message bundle requires MessageHeader and focus resource")
        return False, errors
    header = entries[0].get("resource") or {}
    if header.get("resourceType") != "MessageHeader":
        errors.append("first entry must be MessageHeader")
    profiles = (header.get("meta") or {}).get("profile") or []
    if NPHIES_MESSAGE_HEADER_PROFILE not in profiles:
        errors.append("MessageHeader missing NPHIES profile")
    focus = entries[1].get("resource") or {}
    if not focus.get("resourceType"):
        errors.append("second entry must contain focus resource")
    return len(errors) == 0, errors
