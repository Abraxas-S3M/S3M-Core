"""Patient companion locale helpers — RTL layout and mixed-direction clinical strings."""

from __future__ import annotations

from enum import Enum
from typing import Iterable, Optional

# Unicode bidi isolates keep Latin report IDs and measurements readable inside Arabic paragraphs.
LRI = "\u2066"
PDI = "\u2069"


class PatientLanguage(str, Enum):
    EN = "en"
    AR = "ar"


def is_rtl(language: str) -> bool:
    return (language or "").strip().lower() in {"ar", "arabic"}


def normalize_language(language: Optional[str], *, default: str = PatientLanguage.EN.value) -> str:
    raw = (language or "").strip().lower()
    if raw in {"", "en", "english"}:
        return PatientLanguage.EN.value
    if raw in {"ar", "arabic"}:
        return PatientLanguage.AR.value
    return default


def choose_template_language(
    preference: str,
    available_languages: Iterable[str],
    *,
    fallback: str = PatientLanguage.EN.value,
) -> tuple[str, bool]:
    """Return language code and whether fallback was used."""
    pref = normalize_language(preference)
    langs = {normalize_language(x) for x in available_languages}
    if pref in langs:
        return pref, False
    if fallback in langs:
        return fallback, True
    if langs:
        # Deterministic pick for demo stability.
        return sorted(langs)[0], True
    return fallback, True


def isolate_ltr_tokens(text: str) -> str:
    """Wrap common mixed-direction tokens (report IDs, ISO dates, SI units) for RTL display."""
    if not text:
        return text
    parts: list[str] = []
    token = ""
    in_token = False

    def flush() -> None:
        nonlocal token, in_token
        if not token:
            return
        if _is_ltr_token(token):
            parts.append(f"{LRI}{token}{PDI}")
        else:
            parts.append(token)
        token = ""
        in_token = False

    for ch in text:
        if ch.isascii() and (ch.isalnum() or ch in {".", "-", "_", "/", "%"}):
            token += ch
            in_token = True
        else:
            flush()
            parts.append(ch)
    flush()
    return "".join(parts)


def _is_ltr_token(token: str) -> bool:
    if not token:
        return False
    if token.replace("-", "").replace(".", "").isdigit():
        return True
    if any(c.isalpha() for c in token) and all(ord(c) < 128 for c in token):
        return True
    return False


def patient_ui_strings(language: str) -> dict[str, str]:
    """Load companion UI strings from merged i18n catalogs (API unchanged for callers)."""
    from src.medical.i18n import translate

    lang = normalize_language(language)
    keys = (
        "page_title",
        "banner",
        "contributions_heading",
        "messages_heading",
        "submit_entry",
        "language_label",
        "language_apply",
        "status_ready",
        "fallback_notice",
        "episode_request_for_update",
        "episode_response_received",
        "episode_under_review",
        "episode_follow_up_complete",
        "btn_submit",
        "mixed_direction_sample",
        "mixed_direction_sample_ar",
        "review.validation_failed",
        "review.pending",
        "review.accepted",
        "review.discrepancy",
        "review.rejected",
        "messages.empty",
        "entries.empty",
        "btn_correct",
        "session.bound_patient",
        "info.phase",
        "error.enter_time",
        "error.symptom_required",
        "error.correction_required",
        "status.submitting",
        "status.duplicate",
        "status.validation_issues",
        "status.received",
        "status.submit_failed",
        "info.no_request",
        "info.response_recorded",
        "seed.required",
        "recent_heading",
        "info_req_heading",
        "info_response_label",
        "btn_info_submit",
        "entry_type_label",
        "entry_type.symptom",
        "entry_type.measurement",
        "entry_type.correction",
        "occurred_at_label",
        "symptom_label",
        "severity_label",
        "notes_label",
        "value_label",
        "unit_label",
        "device_label",
        "device_placeholder",
        "target_id_label",
        "correction_text_label",
        "hijri_toggle",
    )
    return {key: translate(f"patient_companion.{key}", locale=lang) for key in keys}