"""Rule-based radiology follow-up extractor — offline-safe baseline for provider comparison."""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from src.medical.model_gateway.tasks import (
    FollowUpExtractionInput,
    FollowUpExtractionOutput,
    ImagingFinding,
    empty_abstain,
)

PRODUCER_ID_DETERMINISTIC = "s3m.det.extract_imaging_followup_recommendation"

# Tactical clinical NLP: patterns are intentionally narrow to limit false positives on synthetic reports.
_NEGATIVE_PATTERNS = (
    re.compile(r"no\s+follow[- ]?up\s+(?:imaging\s+)?(?:is\s+)?(?:required|needed|recommended)", re.I),
    re.compile(r"no\s+further\s+(?:imaging|workup)", re.I),
    re.compile(r"routine\s+care\s+only", re.I),
)

_AMBIGUOUS_PATTERNS = (
    re.compile(r"clinical\s+correlation\s+(?:is\s+)?recommended", re.I),
    re.compile(r"cannot\s+exclude", re.I),
    re.compile(r"indeterminate\s+(?:but|without)\s+clear", re.I),
)

_SIZE_MM = re.compile(
    r"(?P<size>\d+(?:\.\d+)?)\s*mm\b",
    re.I,
)

_NODULE = re.compile(
    r"(?:(?P<site_a>right\s+upper\s+lobe|left\s+lower\s+lobe|RUL|LUL|pulmonary|lung)\b[^.\n]{0,120}?"
    r"(?P<size_a>\d+(?:\.\d+)?)\s*mm[^.\n]{0,120}?(?:nodule|opacity)"
    r"|(?P<size_b>\d+(?:\.\d+)?)\s*mm[^.\n]{0,120}?"
    r"(?P<site_b>right\s+upper\s+lobe|left\s+lower\s+lobe|RUL|LUL|pulmonary|lung)\b[^.\n]{0,80}?(?:nodule|opacity))",
    re.I,
)

_INCIDENTAL = re.compile(
    r"(?P<organ>adrenal|thyroid|renal|kidney|liver|hepatic)\b[^.\n]{0,160}?"
    r"(?P<size>\d+(?:\.\d+)?)\s*mm[^.\n]{0,80}?(?:lesion|nodule|mass|incidentaloma)?",
    re.I,
)

_FOLLOWUP_INTERVAL = re.compile(
    r"(?:follow[- ]?up|repeat|surveillance)\s+(?:CT|MRI|ultrasound|imaging)?\s*"
    r"(?:in\s+)?(?P<ival>\d+)\s*(?P<unit>month|months|year|years|week|weeks)",
    re.I,
)

_GUIDELINE = re.compile(r"(Fleischner|ACR|ATA|Bosniak|LI-RADS)", re.I)


def _sentence_span(text: str, start: int, end: int) -> Tuple[str, List[int]]:
    """Expand match to sentence boundaries for clinician-auditable citations."""
    left = text.rfind(".", 0, start)
    left = left + 1 if left >= 0 else 0
    right = text.find(".", end)
    right = len(text) if right < 0 else right + 1
    sentence = text[left:right].strip()
    s_start = text.find(sentence, left)
    if s_start < 0:
        s_start = start
        sentence = text[start:end]
    return sentence, [s_start, s_start + len(sentence)]


def _parse_interval_months(text: str) -> Optional[str]:
    m = _FOLLOWUP_INTERVAL.search(text)
    if not m:
        return None
    n = int(m.group("ival"))
    unit = (m.group("unit") or "months").lower()
    if "year" in unit:
        n *= 12
    elif "week" in unit:
        n = max(1, n // 4)
    return f"{n}_months"


def _body_site_from_match(kind: str, groups: dict) -> str:
    if kind == "nodule":
        site = str(groups.get("site") or "lung").lower()
        if "rul" in site or "right upper" in site:
            return "lung_rul"
        if "lul" in site or "left" in site:
            return "lung_lul"
        return "lung"
    organ = str(groups.get("organ") or "unknown").lower()
    if organ in {"kidney", "renal"}:
        return "kidney"
    return organ


def produce_deterministic_followup(inp: FollowUpExtractionInput) -> FollowUpExtractionOutput:
    inp.validate()
    text = inp.report_text

    for pat in _NEGATIVE_PATTERNS:
        m = pat.search(text)
        if m:
            sentence, span = _sentence_span(text, m.start(), m.end())
            return FollowUpExtractionOutput(
                findings=[],
                abstain=False,
                abstain_reason=None,
                producer_id=PRODUCER_ID_DETERMINISTIC,
            )

    if any(p.search(text) for p in _AMBIGUOUS_PATTERNS) and not _FOLLOWUP_INTERVAL.search(text):
        return empty_abstain("ambiguous_recommendation_language", producer_id=PRODUCER_ID_DETERMINISTIC)

    findings: List[ImagingFinding] = []
    interval = _parse_interval_months(text)
    guideline = None
    gm = _GUIDELINE.search(text)
    if gm:
        guideline = gm.group(1)

    for m in _NODULE.finditer(text):
        size_raw = m.group("size_a") or m.group("size_b")
        if not size_raw:
            continue
        size = float(size_raw)
        groups = {
            "site": m.group("site_a") or m.group("site_b") or "lung",
        }
        sentence, span = _sentence_span(text, m.start(), m.end())
        action = "ct_surveillance" if interval else "clinical_correlation"
        findings.append(
            ImagingFinding(
                finding_text=sentence[:240],
                body_site=_body_site_from_match("nodule", groups),
                size_mm=size,
                recommended_action=action,
                recommended_interval=interval,
                guideline_cited=guideline,
                source_sentence=sentence,
                source_char_span=span,
            )
        )

    for m in _INCIDENTAL.finditer(text):
        if any(f.source_char_span[0] <= m.start() <= f.source_char_span[1] for f in findings):
            continue
        size = float(m.group("size"))
        sentence, span = _sentence_span(text, m.start(), m.end())
        organ_site = _body_site_from_match("incidental", m.groupdict())
        findings.append(
            ImagingFinding(
                finding_text=sentence[:240],
                body_site=organ_site,
                size_mm=size,
                recommended_action="imaging_followup" if interval else "specialist_referral",
                recommended_interval=interval,
                guideline_cited=guideline,
                source_sentence=sentence,
                source_char_span=span,
            )
        )

    if not findings and _FOLLOWUP_INTERVAL.search(text):
        m = _FOLLOWUP_INTERVAL.search(text)
        assert m is not None
        sentence, span = _sentence_span(text, m.start(), m.end())
        size_m = _SIZE_MM.search(text)
        size_val = float(size_m.group("size")) if size_m else None
        findings.append(
            ImagingFinding(
                finding_text=sentence[:240],
                body_site="unspecified",
                size_mm=size_val,
                recommended_action="imaging_followup",
                recommended_interval=interval,
                guideline_cited=guideline,
                source_sentence=sentence,
                source_char_span=span,
            )
        )

    if not findings:
        return empty_abstain("no_actionable_followup_language_detected", producer_id=PRODUCER_ID_DETERMINISTIC)

    return FollowUpExtractionOutput(
        findings=findings,
        abstain=False,
        abstain_reason=None,
        producer_id=PRODUCER_ID_DETERMINISTIC,
    )