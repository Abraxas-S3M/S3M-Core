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
    lang = normalize_language(language)
    if lang == PatientLanguage.AR.value:
        return {
            "page_title": "رفيق المريض (وهمي)",
            "banner": "رفيق مريض وهمي — ليس للاستخدام السريري.",
            "contributions_heading": "مساهماتي",
            "messages_heading": "رسائل الرعاية",
            "submit_entry": "إرسال إدخال",
            "language_label": "اللغة",
            "status_ready": "جاهز (عرض وهمي آمن دون اتصال).",
            "fallback_notice": "الترجمة المعتمدة غير متوفرة؛ تم عرض النص الإنجليزي.",
            "episode_request_for_update": "طلب تحديث",
            "episode_response_received": "تم استلام الرد",
            "episode_under_review": "قيد المراجعة",
            "episode_follow_up_complete": "اكتمل المتابعة",
        }
    return {
        "page_title": "My care companion (synthetic)",
        "banner": "SYNTHETIC patient companion — not for clinical use.",
        "contributions_heading": "My contributions",
        "messages_heading": "Care messages",
        "submit_entry": "Submit entry",
        "language_label": "Language",
        "status_ready": "Ready (offline-safe demo view).",
        "fallback_notice": "Approved translation unavailable; showing English wording.",
        "episode_request_for_update": "Request for update",
        "episode_response_received": "Response received",
        "episode_under_review": "Under review",
        "episode_follow_up_complete": "Follow-up complete",
    }