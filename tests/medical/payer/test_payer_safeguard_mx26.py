"""Payer safeguard rejects adverse coverage language in generated documentation."""

from __future__ import annotations

import pytest

from src.medical.payer.da_vinci.pas import synthetic_payer_claim_response
from src.medical.payer.safeguard import PayerSafeguardViolation, reject_adverse_coverage_text
from src.medical.payer.models import PasStubRespondRequest
from tests.medical.payer.conftest import PATIENT


def test_reject_adverse_coverage_text() -> None:
    with pytest.raises(PayerSafeguardViolation):
        reject_adverse_coverage_text("Coverage denied for this service")


def test_pas_stub_rejects_denial_note(payer_service, payer_principal) -> None:
    with pytest.raises(PayerSafeguardViolation):
        payer_service.pas_stub_respond(
            PasStubRespondRequest(claim_id="pas-claim-test", outcome_note="Coverage denied"),
            principal=payer_principal,
            patient_ref=PATIENT,
        )


def test_stub_response_uses_queued_outcome_only() -> None:
    bundle = synthetic_payer_claim_response(claim_id="pas-claim-test")
    response = bundle["entry"][0]["resource"]
    assert response["outcome"] == "queued"
    assert "denied" not in response["disposition"].lower()
