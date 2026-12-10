"""Hospital workbench + access admin UI strings (en/ar) — mirrors patient companion locale pattern."""

from __future__ import annotations

from src.medical.patient_companion.locale import is_rtl, normalize_language


def workbench_ui_strings(language: str) -> dict[str, str]:
    lang = normalize_language(language)
    if lang == "ar":
        return {
            "language_label": "اللغة",
            "model_drafts_heading": "مسودات من نماذج الذكاء الاصطناعي",
            "provenance_engine_internal": "محرك S3M داخلي",
            "provenance_engine_external": "مورّد خارجي",
            "provenance_model": "النموذج",
            "provenance_revision": "المراجعة",
            "provenance_generated_at": "وقت التوليد",
            "provenance_cost": "التكلفة التقديرية",
            "draft_banner": "مسودة — يلزم مراجعة الطبيب",
            "btn_accept": "قبول",
            "btn_edit": "تعديل وقبول",
            "btn_reject": "رفض",
            "disagreement_heading": "اختلاف بين المخرجات",
            "report_body_heading": "نص التقرير المستشهد به",
            "highlight_note": "تم تمييز الجملة المستشهد بها في التقرير.",
            "empty_model_drafts": "لا توجد مسودات نموذج مفتوحة لهذا السياق.",
            "review_submitted": "تم تسجيل قرار المراجعة.",
        }
    return {
        "language_label": "Language",
        "model_drafts_heading": "Model-generated drafts",
        "provenance_engine_internal": "Internal S3M engine",
        "provenance_engine_external": "External vendor",
        "provenance_model": "Model",
        "provenance_revision": "Revision",
        "provenance_generated_at": "Generated",
        "provenance_cost": "Est. cost",
        "draft_banner": "DRAFT — clinician review required",
        "btn_accept": "Accept",
        "btn_edit": "Edit & accept",
        "btn_reject": "Reject",
        "disagreement_heading": "Disagreement — compare outputs",
        "report_body_heading": "Cited report passage",
        "highlight_note": "Cited source sentence highlighted in report.",
        "empty_model_drafts": "No open model drafts for this encounter context.",
        "review_submitted": "Review decision recorded.",
    }


def access_admin_ui_strings(language: str) -> dict[str, str]:
    lang = normalize_language(language)
    if lang == "ar":
        return {
            "language_label": "اللغة",
            "model_providers_heading": "مزودو النماذج (MG-05)",
            "col_enabled": "مفعّل",
            "col_provider": "المزوّد",
            "col_engine": "فئة المحرك",
            "col_model": "معرّف النموذج",
            "col_data_classes": "فئات البيانات المسموحة",
            "col_baa": "اتفاقية BAA",
            "col_zdr": "حذف صفري",
            "col_health": "الصحة",
            "col_mtd_spend": "إنفاق الشهر",
            "col_budget": "الميزانية",
            "yes": "نعم",
            "no": "لا",
            "engine_internal": "S3M داخلي",
            "engine_external": "مورّد خارجي",
        }
    return {
        "language_label": "Language",
        "model_providers_heading": "Model providers (MG-05)",
        "col_enabled": "Enabled",
        "col_provider": "Provider",
        "col_engine": "Engine class",
        "col_model": "Model id",
        "col_data_classes": "Allowed data classes",
        "col_baa": "BAA",
        "col_zdr": "ZDR",
        "col_health": "Health",
        "col_mtd_spend": "MTD spend",
        "col_budget": "Budget",
        "yes": "Yes",
        "no": "No",
        "engine_internal": "Internal S3M",
        "engine_external": "External vendor",
    }


def layout_direction(language: str) -> str:
    return "rtl" if is_rtl(language) else "ltr"