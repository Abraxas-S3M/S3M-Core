"""Hospital workbench + access admin UI strings — loaded from i18n catalogs (MX-31)."""

from __future__ import annotations

from src.medical.i18n import translate
from src.medical.patient_companion.locale import is_rtl, normalize_language

_WORKBENCH_KEYS = (
    "language_label",
    "model_drafts_heading",
    "provenance_engine_internal",
    "provenance_engine_external",
    "provenance_model",
    "provenance_revision",
    "provenance_generated_at",
    "provenance_cost",
    "draft_banner",
    "btn_accept",
    "btn_edit",
    "btn_reject",
    "disagreement_heading",
    "report_body_heading",
    "highlight_note",
    "empty_model_drafts",
    "review_submitted",
)

_ADMIN_KEYS = (
    "language_label",
    "model_providers_heading",
    "col_enabled",
    "col_provider",
    "col_engine",
    "col_model",
    "col_data_classes",
    "col_baa",
    "col_zdr",
    "col_health",
    "col_mtd_spend",
    "col_budget",
    "yes",
    "no",
    "engine_internal",
    "engine_external",
)


def _domain_strings(keys: tuple[str, ...], language: str) -> dict[str, str]:
    lang = normalize_language(language)
    return {key: translate(f"model_governance.{key}", locale=lang) for key in keys}


def workbench_ui_strings(language: str) -> dict[str, str]:
    return _domain_strings(_WORKBENCH_KEYS, language)


def access_admin_ui_strings(language: str) -> dict[str, str]:
    return _domain_strings(_ADMIN_KEYS, language)


def layout_direction(language: str) -> str:
    return "rtl" if is_rtl(language) else "ltr"
