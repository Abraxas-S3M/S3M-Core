"""Patient and clinician views for bilingual outbound messages and delivery receipts."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.patient_companion.locale import isolate_ltr_tokens, is_rtl, patient_ui_strings
from src.medical.patient_companion.messaging_models import (
    CareEpisodePhase,
    OutboundMessageStatus,
    OutboundPatientMessage,
    PatientMessageTemplateVersion,
    SimulatedDeliveryReceipt,
    TemplateApprovalStatus,
)


def template_summary_for_clinician(template: PatientMessageTemplateVersion) -> Dict[str, Any]:
    return {
        "template_version_id": template.template_version_id,
        "template_key": template.template_key,
        "version": template.version,
        "language": template.language,
        "intended_use": template.intended_use,
        "approving_role": template.approving_role,
        "effective_at": template.effective_at,
        "status": template.status.value,
        "clinical_source_id": template.clinical_source_id,
        "clinical_source_revision": template.clinical_source_revision,
        "translation_of_language": template.translation_of_language,
        "body": template.body,
    }


def patient_delivery_card(
    *,
    message: OutboundPatientMessage,
    template: PatientMessageTemplateVersion,
    receipts: List[SimulatedDeliveryReceipt],
    language_preference: str,
    episode_phase: CareEpisodePhase,
) -> Dict[str, Any]:
    latest = receipts[-1] if receipts else None
    display_lang = latest.language_shown if latest else language_preference
    strings = patient_ui_strings(display_lang)
    body = latest.text_shown if latest else template.body
    if is_rtl(display_lang):
        body = isolate_ltr_tokens(body)
    return {
        "message_id": message.message_id,
        "episode_id": message.episode_id,
        "episode_phase": episode_phase.value,
        "episode_phase_label": strings.get(
            f"episode_{episode_phase.value}", episode_phase.value.replace("_", " ")
        ),
        "delivery_status": message.status.value,
        "template_status": template.status.value,
        "language_shown": display_lang,
        "text_shown": body,
        "used_fallback": latest.used_fallback if latest else False,
        "delivered_at": latest.delivered_at if latest else None,
        "immutable_receipt": latest.to_dict() if latest else None,
        "layout_direction": "rtl" if is_rtl(display_lang) else "ltr",
        "clinical_source": {
            "source_id": message.clinical_source_id,
            "revision": message.clinical_source_revision,
        },
        "linked_template_version_id": template.template_version_id,
    }


def clinician_workbench_response(
    *,
    response: Dict[str, Any],
    request: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Expose original patient text and review state for Arabic (or any language) responses."""
    language = str(response.get("language") or "en")
    return {
        "response_id": response.get("response_id"),
        "request_id": response.get("request_id"),
        "response_revision": response.get("response_revision"),
        "status": response.get("status"),
        "review_id": response.get("review_id"),
        "submitted_at": response.get("submitted_at"),
        "language": language,
        "original_text": response.get("body"),
        "review_state": response.get("status"),
        "request_purpose": (request or {}).get("purpose"),
        "request_phase": (request or {}).get("patient_phase") if request else None,
        "layout_direction": "rtl" if is_rtl(language) else "ltr",
    }


def pick_approved_template(
    templates: List[PatientMessageTemplateVersion],
    *,
    template_key: str,
    language: str,
    fallback_language: str = "en",
) -> tuple[Optional[PatientMessageTemplateVersion], bool]:
    approved = [
        t
        for t in templates
        if t.template_key == template_key and t.status == TemplateApprovalStatus.APPROVED
    ]
    by_lang = {t.language: t for t in approved}
    if language in by_lang:
        return by_lang[language], False
    if fallback_language in by_lang:
        return by_lang[fallback_language], True
    return None, True