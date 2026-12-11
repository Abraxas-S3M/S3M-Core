"""NPHIES adapter message bundle structure tests."""

from __future__ import annotations

from src.medical.payer.models import NphiesClaimRequest, NphiesEligibilityRequest, NphiesPriorAuthRequest
from src.medical.payer.nphies.adapter import validate_nphies_message
from tests.medical.payer.conftest import PATIENT


def test_nphies_eligibility_message_structure(payer_service, payer_principal) -> None:
    result = payer_service.nphies_eligibility(
        NphiesEligibilityRequest(),
        principal=payer_principal,
        patient_ref=PATIENT,
    )
    ok, errors = validate_nphies_message(result["bundle"])
    assert ok, errors


def test_nphies_prior_auth_message_structure(payer_service, payer_principal) -> None:
    result = payer_service.nphies_prior_auth(
        NphiesPriorAuthRequest(),
        principal=payer_principal,
        patient_ref=PATIENT,
    )
    bundle = result["bundle"]
    ok, errors = validate_nphies_message(bundle)
    assert ok, errors
    focus = bundle["entry"][1]["resource"]
    assert focus["resourceType"] == "Claim"
    assert focus["use"] == "preauthorization"


def test_nphies_claim_message_structure(payer_service, payer_principal) -> None:
    result = payer_service.nphies_claim(
        NphiesClaimRequest(), principal=payer_principal, patient_ref=PATIENT
    )
    ok, errors = validate_nphies_message(result["bundle"])
    assert ok, errors
