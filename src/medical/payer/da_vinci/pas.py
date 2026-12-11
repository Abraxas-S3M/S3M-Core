"""Da Vinci PAS — prior authorization Claim bundles and synthetic payer stub responses."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List

from src.medical.payer.da_vinci.pas_validate import (
    PAS_CLAIM_PROFILE,
    PAS_CLAIM_RESPONSE_PROFILE,
)
from src.medical.payer.safeguard import _DRAFT_NOTICE, reject_adverse_coverage_text

MEDX_SYSTEM = "https://medx.abraxas.local/fhir"


def build_pas_submit_bundle(
    *,
    patient_ref: str,
    practitioner_ref: str,
    service_code: str,
    service_display: str,
    questionnaire_response_id: str | None = None,
) -> Dict[str, Any]:
    """Build a PAS Claim bundle for exchange (documentation draft — not an adjudication outcome)."""
    claim_id = f"pas-claim-{uuid.uuid4().hex[:12]}"
    claim: Dict[str, Any] = {
        "resourceType": "Claim",
        "id": claim_id,
        "meta": {"profile": [PAS_CLAIM_PROFILE]},
        "status": "active",
        "type": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/claim-type",
                    "code": "professional",
                }
            ]
        },
        "use": "preauthorization",
        "patient": {"reference": patient_ref},
        "created": "2024-06-15",
        "provider": {"reference": practitioner_ref},
        "priority": {"coding": [{"code": "normal"}]},
        "item": [
            {
                "sequence": 1,
                "productOrService": {
                    "coding": [{"system": MEDX_SYSTEM, "code": service_code, "display": service_display}],
                },
                "servicedDate": "2024-06-15",
            }
        ],
        "supportingInfo": [],
    }
    if questionnaire_response_id:
        claim["supportingInfo"].append(
            {
                "sequence": 1,
                "category": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/claiminformationcategory",
                            "code": "info",
                        }
                    ]
                },
                "valueReference": {"reference": f"QuestionnaireResponse/{questionnaire_response_id}"},
            }
        )

    reject_adverse_coverage_text(service_display)
    entries: List[Dict[str, Any]] = [{"resource": claim}]
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "timestamp": "2024-06-15T12:00:00Z",
        "identifier": {"system": f"{MEDX_SYSTEM}/pas", "value": claim_id},
        "entry": entries,
    }


def synthetic_payer_claim_response(
    *, claim_id: str, outcome_note: str = "Synthetic stub received for documentation"
) -> Dict[str, Any]:
    """
    Payer stub acknowledges receipt only — uses in-progress processing, never coverage denial.
    """
    reject_adverse_coverage_text(outcome_note)
    response_id = f"pas-response-{uuid.uuid4().hex[:12]}"
    claim_response: Dict[str, Any] = {
        "resourceType": "ClaimResponse",
        "id": response_id,
        "meta": {"profile": [PAS_CLAIM_RESPONSE_PROFILE]},
        "status": "active",
        "type": {
            "coding": [
                {"system": "http://terminology.hl7.org/CodeSystem/claim-type", "code": "professional"}
            ]
        },
        "use": "preauthorization",
        "patient": {"reference": "Patient/synthetic"},
        "created": "2024-06-15",
        "request": {"reference": f"Claim/{claim_id}"},
        "outcome": "queued",
        "disposition": f"{outcome_note}. {_DRAFT_NOTICE}.",
        "processNote": [
            {"type": "display", "text": _DRAFT_NOTICE},
            {"type": "print", "text": "Synthetic payer sandbox — human adjudication required."},
        ],
    }
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [{"resource": claim_response}],
    }
