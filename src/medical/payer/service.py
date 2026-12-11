"""Payer prior-authorization documentation service (Da Vinci + NPHIES synthetic stubs)."""

from __future__ import annotations

from typing import Any, Dict, Set

from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.payer.da_vinci.crd import cds_hooks_discovery, coverage_requirements_cards
from src.medical.payer.da_vinci.dtr import build_questionnaire_response
from src.medical.payer.da_vinci.pas import build_pas_submit_bundle, synthetic_payer_claim_response
from src.medical.payer.da_vinci.pas_validate import validate_pas_bundle
from src.medical.payer.evidence_port import (
    PetEvidenceTwinReader,
    default_synthetic_pet_context,
)
from src.medical.payer.models import (
    DRAFT_NOTICE,
    DtrPopulateRequest,
    NphiesClaimRequest,
    NphiesEligibilityRequest,
    NphiesPriorAuthRequest,
    PasStubRespondRequest,
    PasSubmitRequest,
    PayerHealthResponse,
)
from src.medical.payer.nphies import adapter as nphies
from src.medical.payer.safeguard import scrub_payload_mapping
from src.medical.payer.store import PayerStore, get_payer_store

SYNTHETIC_CONSENT_PATIENT = "patient-demo-payer"


class PayerService:
    def __init__(self, *, store: PayerStore | None = None) -> None:
        self._store = store or get_payer_store()
        self._evidence = PetEvidenceTwinReader()

    @require_consent(category="care_coordination", purpose="payer_prior_auth_documentation")
    def health(self, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT) -> PayerHealthResponse:
        append_audit("payer", "health_check", {"patient_ref": patient_ref})
        _ = t("payer.health.banner", locale="en")
        return PayerHealthResponse()

    def cds_hooks_discovery(self) -> Dict[str, Any]:
        append_audit("payer", "crd_discovery", {})
        return cds_hooks_discovery()

    @require_consent(category="care_coordination", purpose="payer_crd_cards")
    def invoke_cds_hook(
        self,
        *,
        payload: Dict[str, Any],
        principal,
        patient_ref: str = SYNTHETIC_CONSENT_PATIENT,
    ) -> Dict[str, Any]:
        hook_context = {
            **payload.get("context", {}),
            "draftOrders": payload.get("draftOrders") or payload.get("context", {}).get("draftOrders") or [],
        }
        cards = coverage_requirements_cards(hook_context=hook_context)
        append_audit("payer", "crd_order_select", {"card_count": len(cards.get("cards", []))})
        return scrub_payload_mapping(cards)

    @require_consent(category="care_coordination", purpose="payer_dtr_populate")
    def populate_dtr(
        self,
        req: DtrPopulateRequest,
        *,
        principal,
        patient_ref: str = SYNTHETIC_CONSENT_PATIENT,
    ) -> Dict[str, Any]:
        feeds: Set[str] = set(req.granted_feed_ids)
        qr = build_questionnaire_response(
            self._evidence,
            tenant_id=req.tenant_id,
            internal_patient_id=req.internal_patient_id,
            granted_feed_ids=feeds,
            service_code=req.service_code,
        )
        packet_id = self._store.save_packet(kind="dtr_questionnaire_response", bundle=qr)
        append_audit(
            "payer",
            "dtr_populated",
            {"packet_id": packet_id, "patient": req.internal_patient_id},
        )
        return {"packet_id": packet_id, "questionnaire_response": qr, "draft_notice": DRAFT_NOTICE}

    def populate_dtr_synthetic_demo(
        self, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT
    ) -> Dict[str, Any]:
        tenant, patient, feeds = default_synthetic_pet_context()
        return self.populate_dtr(
            DtrPopulateRequest(
                tenant_id=tenant,
                internal_patient_id=patient,
                granted_feed_ids=sorted(feeds),
            ),
            principal=principal,
            patient_ref=patient_ref,
        )

    @require_consent(category="care_coordination", purpose="payer_pas_submit")
    def submit_pas(
        self, req: PasSubmitRequest, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT
    ) -> Dict[str, Any]:
        bundle = build_pas_submit_bundle(
            patient_ref=req.patient_ref,
            practitioner_ref=req.practitioner_ref,
            service_code=req.service_code,
            service_display=req.service_display,
            questionnaire_response_id=req.questionnaire_response_id,
        )
        ok, errors = validate_pas_bundle(bundle)
        if not ok:
            return {"error": "pas_validation_failed", "details": errors}
        packet_id = self._store.save_packet(kind="pas_submit", bundle=bundle)
        append_audit("payer", "pas_submit", {"packet_id": packet_id})
        claim_id = bundle["entry"][0]["resource"]["id"]
        return {
            "packet_id": packet_id,
            "claim_id": claim_id,
            "bundle": bundle,
            "draft_notice": DRAFT_NOTICE,
        }

    @require_consent(category="care_coordination", purpose="payer_pas_stub")
    def pas_stub_respond(
        self, req: PasStubRespondRequest, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT
    ) -> Dict[str, Any]:
        bundle = synthetic_payer_claim_response(claim_id=req.claim_id, outcome_note=req.outcome_note)
        ok, errors = validate_pas_bundle(
            {
                "resourceType": "Bundle",
                "type": "collection",
                "entry": bundle.get("entry", []),
            }
        )
        if not ok:
            return {"error": "pas_response_validation_failed", "details": errors}
        packet_id = self._store.save_packet(kind="pas_stub_response", bundle=bundle)
        append_audit("payer", "pas_stub_response", {"packet_id": packet_id, "claim_id": req.claim_id})
        return {"packet_id": packet_id, "bundle": bundle, "draft_notice": DRAFT_NOTICE}

    @require_consent(category="care_coordination", purpose="nphies_eligibility")
    def nphies_eligibility(
        self, req: NphiesEligibilityRequest, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT
    ) -> Dict[str, Any]:
        bundle = nphies.eligibility_request(patient_ref=req.patient_ref)
        ok, errors = nphies.validate_nphies_message(bundle)
        if not ok:
            return {"error": "nphies_validation_failed", "details": errors}
        packet_id = self._store.save_packet(kind="nphies_eligibility", bundle=bundle)
        append_audit("payer", "nphies_eligibility", {"packet_id": packet_id})
        return {"packet_id": packet_id, "bundle": bundle, "draft_notice": DRAFT_NOTICE}

    @require_consent(category="care_coordination", purpose="nphies_prior_auth")
    def nphies_prior_auth(
        self, req: NphiesPriorAuthRequest, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT
    ) -> Dict[str, Any]:
        bundle = nphies.prior_authorization_request(
            patient_ref=req.patient_ref,
            item_code=req.item_code,
            item_display=req.item_display,
        )
        ok, errors = nphies.validate_nphies_message(bundle)
        if not ok:
            return {"error": "nphies_validation_failed", "details": errors}
        packet_id = self._store.save_packet(kind="nphies_prior_auth", bundle=bundle)
        append_audit("payer", "nphies_prior_auth", {"packet_id": packet_id})
        return {"packet_id": packet_id, "bundle": bundle, "draft_notice": DRAFT_NOTICE}

    @require_consent(category="care_coordination", purpose="nphies_claim")
    def nphies_claim(
        self, req: NphiesClaimRequest, *, principal, patient_ref: str = SYNTHETIC_CONSENT_PATIENT
    ) -> Dict[str, Any]:
        bundle = nphies.claim_request(patient_ref=req.patient_ref, item_code=req.item_code)
        ok, errors = nphies.validate_nphies_message(bundle)
        if not ok:
            return {"error": "nphies_validation_failed", "details": errors}
        packet_id = self._store.save_packet(kind="nphies_claim", bundle=bundle)
        append_audit("payer", "nphies_claim", {"packet_id": packet_id})
        return {"packet_id": packet_id, "bundle": bundle, "draft_notice": DRAFT_NOTICE}


_SERVICE: PayerService | None = None


def get_payer_service() -> PayerService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = PayerService()
    return _SERVICE


def reset_payer_service_for_tests() -> None:
    global _SERVICE
    _SERVICE = None
