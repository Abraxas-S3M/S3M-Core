"""CDS Hooks card builders — draft clinical suggestions only (never auto-accept)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from src.medical.platform_hooks import t
from src.medical.precision.interaction_graph import Finding
from src.medical.smart_interop.config import load_smart_interop_config

_DRAFT = "DRAFT — clinician review required"


def _source_block() -> Dict[str, str]:
    return {
        "label": "Abraxas MEDX Precision (synthetic)",
        "url": load_smart_interop_config().get("smart", {}).get("precision_smart_app_url", "/"),
    }


def _indicator_for_severity(severity: str) -> str:
    return {
        "info": "info",
        "caution": "warning",
        "major": "warning",
        "contraindicated": "critical",
    }.get(severity, "info")


def build_medication_cards(
    findings: Sequence[Finding],
    *,
    precision_app_url: str,
    locale: str = "en",
) -> List[Dict[str, Any]]:
    cards: List[Dict[str, Any]] = []
    banner = t("cds.medication.banner", locale=locale, domain="smart_interop") or _DRAFT
    for idx, finding in enumerate(findings):
        if finding.severity == "info" and finding.mechanism == "unknown_item":
            continue
        card_id = f"medx-interaction-{idx}"
        suggestions: List[Dict[str, Any]] = []
        if finding.mechanism.startswith("pgx:"):
            suggestions.append(
                {
                    "label": t("cds.suggest.review_pgx", locale=locale, domain="smart_interop")
                    or "Review PGx-guided alternative (clinician)",
                    "uuid": f"{card_id}-suggest-pgx",
                    "isRecommended": False,
                }
            )
        if finding.severity in ("major", "contraindicated"):
            suggestions.append(
                {
                    "label": t("cds.suggest.alt_medication", locale=locale, domain="smart_interop")
                    or "Consider alternative therapy — clinician decision",
                    "uuid": f"{card_id}-suggest-alt",
                    "isRecommended": False,
                }
            )
        cards.append(
            {
                "uuid": card_id,
                "summary": f"{banner}: {finding.message}",
                "detail": f"{finding.mechanism} | source={finding.source_id} {finding.evidence_pointer}",
                "indicator": _indicator_for_severity(finding.severity),
                "source": _source_block(),
                "suggestions": suggestions,
                "links": [
                    {
                        "label": t("cds.link.precision_app", locale=locale, domain="smart_interop")
                        or "Open Precision SMART app",
                        "url": precision_app_url,
                        "type": "absolute",
                    }
                ],
            }
        )
    return cards


def build_patient_view_summary_card(
    *,
    open_obligations: Sequence[Mapping[str, Any]],
    rpm_alerts: Sequence[Mapping[str, Any]],
    locale: str = "en",
) -> Dict[str, Any]:
    banner = t("cds.patient_view.banner", locale=locale, domain="smart_interop") or _DRAFT
    ob_lines = [
        f"• {o.get('title') or o.get('obligation_id')} ({o.get('status')})"
        for o in open_obligations[:8]
    ]
    rpm_lines = [
        f"• {a.get('kind')}: {a.get('detail') or a.get('program_key')}"
        for a in rpm_alerts[:8]
    ]
    detail_parts = [banner]
    if ob_lines:
        detail_parts.append("Follow-up obligations:\n" + "\n".join(ob_lines))
    if rpm_lines:
        detail_parts.append("RPM exceptions:\n" + "\n".join(rpm_lines))
    if not ob_lines and not rpm_lines:
        detail_parts.append("No open follow-up obligations or RPM exceptions in synthetic store.")
    indicator = "warning" if rpm_lines else "info"
    if any(str(o.get("is_overdue")) == "True" or o.get("is_overdue") for o in open_obligations):
        indicator = "warning"
    return {
        "uuid": "medx-patient-view-summary",
        "summary": t("cds.patient_view.summary", locale=locale, domain="smart_interop")
        or f"{banner}: follow-up + RPM snapshot",
        "detail": "\n\n".join(detail_parts),
        "indicator": indicator,
        "source": _source_block(),
    }


def extract_medication_codes(context: Mapping[str, Any]) -> List[str]:
    """Resolve medication display/RxNorm codes from CDS hook context draftMedication / selections."""
    names: List[str] = []
    draft = context.get("draftMedication") or context.get("medications")
    if isinstance(draft, dict):
        code = draft.get("code") or {}
        if isinstance(code, dict):
            for coding in code.get("coding") or []:
                display = (coding or {}).get("display") or (coding or {}).get("code")
                if display:
                    names.append(_normalize_drug_name(str(display)))
        text = draft.get("text")
        if text:
            names.append(_normalize_drug_name(str(text)))
    selections = context.get("selections")
    if isinstance(selections, list):
        for sel in selections:
            if not isinstance(sel, dict):
                continue
            for coding in sel.get("coding") or []:
                display = (coding or {}).get("display")
                if display:
                    names.append(_normalize_drug_name(str(display)))
    return [n for n in names if n]


def _normalize_drug_name(name: str) -> str:
    return name.strip().lower().replace(" tablet", "").split()[0]
