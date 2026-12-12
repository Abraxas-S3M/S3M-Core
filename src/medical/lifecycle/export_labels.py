"""FHIR export sensitivity labels — HL7 confidentiality codes and Part 2 redisclosure notice."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Sequence, Set

from src.medical.access_lifecycle.consent_enforcement import decide
from src.medical.access_lifecycle.consent_models import ConsentDataCategory
from src.medical.workflow.principal import MedxWorkflowPrincipal

# HL7 v3 Confidentiality (subset used for synthetic MEDX exports).
_HL7_CONFIDENTIALITY = {
    "N": "normal",
    "R": "restricted",
    "V": "very restricted",
}

# FHIR security label system for sensitivity flags (synthetic coding).
_SENSITIVITY_SYSTEM = "http://terminology.hl7.org/CodeSystem/v3-ActCode"
_PART2_CODE = "ETH"
_PART2_PART2_CODE = "42CFRPart2"
_MENTAL_HEALTH = "PSY"
_HIV = "HIV"


PART2_REDISCLOSURE_NOTICE = (
    "Federal law (42 CFR Part 2) prohibits redisclosure of substance use disorder records "
    "without patient consent. DRAFT — clinician review required."
)


@dataclass(frozen=True)
class ExportLabelContext:
    categories: Set[str]
    mental_health: bool = False
    hiv: bool = False
    restricted: bool = False


def labels_from_categories(categories: Sequence[str]) -> ExportLabelContext:
    normalized = {c.lower().replace("-", "_") for c in categories}
    return ExportLabelContext(
        categories=normalized,
        mental_health="mental_health" in normalized,
        hiv="hiv" in normalized or "hiv_aids" in normalized,
        restricted="restricted" in normalized or ConsentDataCategory.SUD_PART2.value in normalized,
    )


def build_fhir_meta_security(ctx: ExportLabelContext) -> List[Dict[str, str]]:
    """Build FHIR meta.security Codings for export bundles."""
    labels: List[Dict[str, str]] = []
    conf = "R" if ctx.restricted else "N"
    labels.append(
        {
            "system": "http://terminology.hl7.org/CodeSystem/v3-Confidentiality",
            "code": conf,
            "display": _HL7_CONFIDENTIALITY[conf],
        }
    )
    if ConsentDataCategory.SUD_PART2.value in ctx.categories or "sud_part2" in ctx.categories:
        labels.append(
            {
                "system": _SENSITIVITY_SYSTEM,
                "code": _PART2_PART2_CODE,
                "display": "42 CFR Part 2",
            }
        )
    if ctx.mental_health:
        labels.append({"system": _SENSITIVITY_SYSTEM, "code": _MENTAL_HEALTH, "display": "psychiatry"})
    if ctx.hiv:
        labels.append({"system": _SENSITIVITY_SYSTEM, "code": _HIV, "display": "HIV/AIDS"})
    if ctx.restricted:
        labels.append({"system": _SENSITIVITY_SYSTEM, "code": "RESTR", "display": "restricted"})
    return labels


def apply_export_labels(
    resource: Mapping[str, Any],
    ctx: ExportLabelContext,
) -> Dict[str, Any]:
    """Attach meta.security and Part 2 redisclosure text on synthetic FHIR exports."""
    out = dict(resource)
    meta = dict(out.get("meta") or {})
    meta["security"] = build_fhir_meta_security(ctx)
    if ConsentDataCategory.SUD_PART2.value in ctx.categories or "sud_part2" in ctx.categories:
        meta["tag"] = list(meta.get("tag") or [])
        meta["tag"].append(
            {
                "system": "urn:medx:lifecycle",
                "code": "part2-redisclosure",
                "display": PART2_REDISCLOSURE_NOTICE,
            }
        )
    out["meta"] = meta
    return out


def consent_allows_export(
    *,
    principal: MedxWorkflowPrincipal,
    patient_ref: str,
    categories: Sequence[str],
    purpose: str = "care_coordination",
) -> bool:
    """Consent engine gate before labelled disclosure leaves MEDX."""
    for category in categories:
        decision = decide(principal, patient_ref, category, purpose, record_access_log=False)
        if decision.outcome.value != "permit":
            return False
    return True
