"""Bilingual patient messaging — templates, approval, simulated companion delivery (synthetic demo)."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.follow_up.errors import InvalidActionError, NotFoundError
from src.medical.follow_up.models import ObligationStatus
from src.medical.patient_companion.follow_up_domain_models import (
    InformationRequestStatus,
    PatientResponseStatus,
    PatientVisiblePhase,
)
from src.medical.patient_companion.follow_up_exchange import (
    FollowUpInformationExchangeService,
    build_follow_up_exchange_service,
    get_follow_up_exchange_service,
)
from src.medical.patient_companion.locale import (
    PatientLanguage,
    choose_template_language,
    isolate_ltr_tokens,
    is_rtl,
    normalize_language,
    patient_ui_strings,
)
from src.medical.patient_companion.messaging_models import (
    CareEpisodePhase,
    ClinicalSourceRevision,
    OutboundMessageStatus,
    OutboundPatientMessage,
    PatientLanguagePreference,
    PatientMessageTemplateVersion,
    SimulatedDeliveryReceipt,
    TemplateApprovalStatus,
)
from src.medical.patient_companion.messaging_store import PatientMessagingStore
from src.medical.patient_companion.messaging_views import (
    clinician_workbench_response,
    patient_delivery_card,
    pick_approved_template,
    template_summary_for_clinician,
)
from src.medical.patient_companion.views import patient_visible_phase

FIXTURE_PATH = (
    Path(__file__).resolve().parents[3] / "fixtures/medical/patient_companion/demo06_bilingual_care_episode.json"
)


class PatientMessagingService:
    def __init__(
        self,
        *,
        store: PatientMessagingStore,
        exchange: FollowUpInformationExchangeService,
    ) -> None:
        self._store = store
        self._exchange = exchange

    def _now_iso(self) -> str:
        return self._exchange._now_iso()

    def seed_demo06_fixture(self) -> Dict[str, Any]:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        when = self._now_iso()
        for src in payload.get("clinical_sources", []):
            self._store.save_clinical_source(
                ClinicalSourceRevision(
                    source_id=str(src["source_id"]),
                    revision=int(src["revision"]),
                    language=str(src["language"]),
                    linked_record_id=str(src["linked_record_id"]),
                    wording=str(src["wording"]),
                    created_at=when,
                )
            )
        template_ids: Dict[str, str] = {}
        for tpl in payload.get("template_versions", []):
            key = f"{tpl['template_key']}:{tpl['language']}:{tpl['version']}"
            tv_id = f"tv-{uuid4().hex[:12]}"
            template_ids[key] = tv_id
            approved_at = tpl["effective_at"] if tpl.get("status") == "approved" else None
            self._store.save_template_version(
                PatientMessageTemplateVersion(
                    template_version_id=tv_id,
                    template_key=str(tpl["template_key"]),
                    version=int(tpl["version"]),
                    language=str(tpl["language"]),
                    intended_use=str(tpl["intended_use"]),
                    approving_role=str(tpl["approving_role"]),
                    effective_at=str(tpl["effective_at"]),
                    status=TemplateApprovalStatus(str(tpl["status"])),
                    clinical_source_id=str(tpl["clinical_source_id"]),
                    clinical_source_revision=int(tpl["clinical_source_revision"]),
                    body=str(tpl["body"]),
                    translation_of_language=tpl.get("translation_of_language"),
                    approved_at=approved_at,
                )
            )
        return {
            "episode_id": payload.get("episode_id"),
            "template_index": template_ids,
            "clinical_source_ids": list({s["source_id"] for s in payload.get("clinical_sources", [])}),
        }

    def set_language_preference(self, *, patient_id: str, language: str) -> Dict[str, Any]:
        pref = PatientLanguagePreference(
            patient_id=patient_id,
            language=normalize_language(language),
            updated_at=self._now_iso(),
        )
        self._store.save_language_preference(pref)
        return {"preference": pref.to_dict(), "ui": patient_ui_strings(pref.language)}

    def get_language_preference(self, patient_id: str) -> str:
        row = self._store.get_language_preference(patient_id)
        if row is None:
            return PatientLanguage.EN.value
        return normalize_language(row.language)

    def approve_template_version(self, *, template_version_id: str, approving_role: str) -> Dict[str, Any]:
        tpl = self._store.get_template_version(template_version_id)
        if tpl is None:
            raise NotFoundError("template version not found")
        tpl.status = TemplateApprovalStatus.APPROVED
        tpl.approving_role = approving_role
        tpl.approved_at = self._now_iso()
        self._store.save_template_version(tpl)
        return {"template": template_summary_for_clinician(tpl)}

    def create_outbound_message(
        self,
        *,
        patient_id: str,
        episode_id: str,
        template_version_id: str,
        information_request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tpl = self._store.get_template_version(template_version_id)
        if tpl is None:
            raise NotFoundError("template version not found")
        if tpl.status != TemplateApprovalStatus.APPROVED:
            raise InvalidActionError("only approved template versions may be used for outbound messages")
        message = OutboundPatientMessage(
            message_id=f"msg-{uuid4().hex[:12]}",
            patient_id=patient_id,
            episode_id=episode_id,
            template_version_id=template_version_id,
            clinical_source_id=tpl.clinical_source_id,
            clinical_source_revision=tpl.clinical_source_revision,
            status=OutboundMessageStatus.PENDING_DELIVERY,
            created_at=self._now_iso(),
            information_request_id=information_request_id,
        )
        self._store.save_outbound_message(message)
        return {"message": message.to_dict(), "template": template_summary_for_clinician(tpl)}

    def register_clinical_source_revision(
        self,
        *,
        source_id: str,
        revision: int,
        language: str,
        linked_record_id: str,
        wording: str,
    ) -> Dict[str, Any]:
        source = ClinicalSourceRevision(
            source_id=source_id,
            revision=revision,
            language=language,
            linked_record_id=linked_record_id,
            wording=wording,
            created_at=self._now_iso(),
        )
        self._store.save_clinical_source(source)
        stale = self._store.mark_pending_stale_for_source(source_id, revision)
        return {"clinical_source": source.to_dict(), "stale_message_ids": stale}

    def resolve_display_text(
        self,
        *,
        template_key: str,
        language_preference: str,
    ) -> tuple[PatientMessageTemplateVersion, bool]:
        templates = self._store.list_template_versions_for_key(template_key)
        lang, used_fallback = choose_template_language(
            language_preference,
            [t.language for t in templates if t.status == TemplateApprovalStatus.APPROVED],
        )
        chosen, _ = pick_approved_template(templates, template_key=template_key, language=lang)
        if chosen is None:
            raise NotFoundError(f"no approved template for key {template_key}")
        return chosen, used_fallback

    def simulate_delivery(
        self,
        *,
        message_id: str,
        delivery_key: str,
        patient_id: str,
        language_preference: Optional[str] = None,
    ) -> Dict[str, Any]:
        existing = self._store.get_delivery_by_key(delivery_key)
        if existing is not None:
            return {
                "delivery": existing.to_dict(),
                "idempotent_replay": True,
                "message_id": existing.message_id,
            }
        message = self._store.get_outbound_message(message_id)
        if message is None or message.patient_id != patient_id:
            raise NotFoundError("outbound message not found for patient")
        if message.status == OutboundMessageStatus.STALE_NEEDS_REVIEW:
            raise InvalidActionError("message stale — return to clinician review before delivery")
        if message.status == OutboundMessageStatus.CANCELLED:
            raise InvalidActionError("message cancelled")
        tpl = self._store.get_template_version(message.template_version_id)
        if tpl is None:
            raise NotFoundError("template missing for message")

        pref = normalize_language(language_preference or self.get_language_preference(patient_id))
        templates = self._store.list_template_versions_for_key(tpl.template_key)
        chosen, used_fallback = pick_approved_template(templates, template_key=tpl.template_key, language=pref)
        if chosen is None:
            raise NotFoundError("no approved translation available")

        text = chosen.body
        if is_rtl(chosen.language):
            text = isolate_ltr_tokens(text)

        grants = self._exchange._repo.list_grants(patient_id)
        active_scopes = [
            g.scope.value for g in grants if g.revoked_at is None  # type: ignore[union-attr]
        ]

        receipt = SimulatedDeliveryReceipt(
            delivery_id=f"del-{uuid4().hex[:12]}",
            message_id=message_id,
            delivery_key=delivery_key,
            delivered_at=self._now_iso(),
            language_shown=chosen.language,
            text_shown=text,
            used_fallback=used_fallback,
            language_preference_at_delivery=pref,
            sharing_scopes_active=active_scopes,
            template_version_id=chosen.template_version_id,
        )
        self._store.save_delivery_receipt(receipt)
        message.status = OutboundMessageStatus.DELIVERED
        self._store.save_outbound_message(message)
        return {
            "delivery": receipt.to_dict(),
            "idempotent_replay": False,
            "message": message.to_dict(),
        }

    def replay_delivery_history(self, message_id: str) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self._store.list_deliveries_for_message(message_id)]

    def episode_phase_for_patient(
        self,
        *,
        patient_id: str,
        obligation_id: Optional[str] = None,
    ) -> CareEpisodePhase:
        requests = self._exchange._repo.list_requests_for_patient(patient_id)
        if obligation_id:
            requests = [r for r in requests if r.obligation_id == obligation_id]
        if not requests:
            return CareEpisodePhase.REQUEST_FOR_UPDATE
        req = sorted(requests, key=lambda r: r.created_at)[-1]
        responses = self._exchange._repo.list_responses_for_request(req.request_id)
        phase = patient_visible_phase(req, responses)
        if req.status == InformationRequestStatus.WITHDRAWN:
            return CareEpisodePhase.REQUEST_FOR_UPDATE
        active = [r for r in responses if r.status not in (PatientResponseStatus.SUPERSEDED,)]
        try:
            ob = self._exchange._follow_up.get_obligation(req.obligation_id)
            if ob.get("status") == ObligationStatus.CLOSED.value:
                return CareEpisodePhase.FOLLOW_UP_COMPLETE
        except Exception:
            pass
        if active:
            latest = max(active, key=lambda r: (r.response_revision, r.submitted_at))
            if latest.status == PatientResponseStatus.RECORDED and phase == PatientVisiblePhase.RECORDED:
                return CareEpisodePhase.FOLLOW_UP_COMPLETE
            if latest.status == PatientResponseStatus.UNDER_REVIEW:
                return CareEpisodePhase.UNDER_REVIEW
            if latest.status == PatientResponseStatus.SUBMITTED:
                return CareEpisodePhase.RESPONSE_RECEIVED
        if phase == PatientVisiblePhase.UNDER_REVIEW:
            return CareEpisodePhase.UNDER_REVIEW
        return CareEpisodePhase.REQUEST_FOR_UPDATE

    def patient_companion_inbox(self, *, patient_id: str, obligation_id: Optional[str] = None) -> Dict[str, Any]:
        lang = self.get_language_preference(patient_id)
        strings = patient_ui_strings(lang)
        cards: List[Dict[str, Any]] = []
        for message in self._store.list_outbound_for_patient(patient_id):
            tpl = self._store.get_template_version(message.template_version_id)
            if tpl is None:
                continue
            receipts = self._store.list_deliveries_for_message(message.message_id)
            phase = self.episode_phase_for_patient(patient_id=patient_id, obligation_id=obligation_id)
            cards.append(
                patient_delivery_card(
                    message=message,
                    template=tpl,
                    receipts=receipts,
                    language_preference=lang,
                    episode_phase=phase,
                )
            )
        home = self._exchange.patient_home(patient_id)
        return {
            "patient_id": patient_id,
            "language_preference": lang,
            "layout_direction": "rtl" if is_rtl(lang) else "ltr",
            "ui_strings": strings,
            "care_messages": cards,
            "information_requests": home.get("information_requests", []),
            "sharing_consents": home.get("sharing_consents", []),
            "episode_phase": self.episode_phase_for_patient(patient_id=patient_id, obligation_id=obligation_id).value,
        }

    def clinician_workbench(
        self,
        *,
        obligation_id: str,
    ) -> Dict[str, Any]:
        bundle = self._exchange.clinician_bundle_for_obligation(obligation_id)
        enriched_requests = []
        for item in bundle.get("requests", []):
            req_dict = dict(item.get("request") or {})
            clinical = {
                "linked_clinical_source_id": req_dict.get("clinical_source_id"),
                "linked_clinical_source_revision": req_dict.get("clinical_source_revision"),
            }
            responses = []
            for resp in item.get("responses", []):
                responses.append(clinician_workbench_response(response=resp, request=req_dict))
            enriched_requests.append({**item, "clinical_linkage": clinical, "responses": responses})
        return {**bundle, "requests": enriched_requests}

    def issue_localized_information_request(
        self,
        *,
        obligation_id: str,
        issuing_actor_id: str,
        template_key: str,
        purpose: str,
        permitted_response_type: str,
        due_at: str,
        clinician_notes: str,
        command_key: str,
        expected_revision: int,
        episode_id: str,
        patient_language: Optional[str] = None,
    ) -> Dict[str, Any]:
        ob = self._exchange._follow_up.get_obligation(obligation_id)
        patient_id = str(ob["patient_id"])
        lang = normalize_language(patient_language or self.get_language_preference(patient_id))
        tpl, used_fallback = self.resolve_display_text(template_key=template_key, language_preference=lang)
        created = self._exchange.create_information_request(
            obligation_id=obligation_id,
            issuing_actor_id=issuing_actor_id,
            purpose=purpose,
            patient_visible_wording=tpl.body,
            permitted_response_type=permitted_response_type,
            due_at=due_at,
            clinician_notes=clinician_notes,
            command_key=command_key,
            expected_revision=expected_revision,
        )
        request_id = created["request"]["request_id"]
        outbound = self.create_outbound_message(
            patient_id=patient_id,
            episode_id=episode_id,
            template_version_id=tpl.template_version_id,
            information_request_id=request_id,
        )
        created["localized_request"] = {
            "template_version_id": tpl.template_version_id,
            "language": tpl.language,
            "used_fallback": used_fallback,
            "clinical_source_id": tpl.clinical_source_id,
            "clinical_source_revision": tpl.clinical_source_revision,
        }
        created["outbound_message"] = outbound["message"]
        # Persist clinical linkage on request dict in repo
        req = self._exchange._repo.get_request(request_id)
        if req is not None:
            from dataclasses import replace

            self._exchange._repo.save_request(
                replace(
                    req,
                    clinical_source_id=tpl.clinical_source_id,
                    clinical_source_revision=tpl.clinical_source_revision,
                    template_version_id=tpl.template_version_id,
                )
            )
        return created

    def submit_patient_response_localized(
        self,
        *,
        request_id: str,
        patient_actor_id: str,
        patient_id: str,
        body: str,
        command_key: str,
        language: str,
        correction_of_response_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        result = self._exchange.submit_patient_response(
            request_id=request_id,
            patient_actor_id=patient_actor_id,
            patient_id=patient_id,
            body=body,
            command_key=command_key,
            correction_of_response_id=correction_of_response_id,
            language=normalize_language(language),
        )
        return result


def _messaging_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_FOLLOW_UP_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/follow_up_inbox.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def clear_patient_messaging_service_cache() -> None:
    get_patient_messaging_service.cache_clear()  # type: ignore[attr-defined]


@lru_cache(maxsize=1)
def get_patient_messaging_service() -> PatientMessagingService:
    db_path = _messaging_db_path()
    exchange = get_follow_up_exchange_service()
    store = PatientMessagingStore(db_path=db_path)
    return PatientMessagingService(store=store, exchange=exchange)


def build_patient_messaging_service(
    *,
    db_path: str = ":memory:",
    exchange: Optional[FollowUpInformationExchangeService] = None,
) -> PatientMessagingService:
    ex = exchange or build_follow_up_exchange_service(db_path=db_path)
    store = PatientMessagingStore(db_path=db_path)
    return PatientMessagingService(store=store, exchange=ex)