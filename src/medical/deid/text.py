"""Clinical note de-identification via Presidio + custom identifier recognizers (synthetic fixtures only).

Automated de-identification is not guaranteed complete. Expert determination or human review
is required before any real-data use or external model egress.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Dict, List, Tuple

from src.medical.deid.config import TEXT_DEID_CONFIG_PATH, arabic_gazetteer_names

_HIGH_CONFIDENCE = 0.85
_TOOL_VERSION_KEY = "presidio"

# Military/tactical: planted identifiers in synthetic adversarial fixtures must not leak externally.
_MRN_PATTERNS = [
    r"\bMRN[:\s-]*#?\s*(\d{6,12})\b",
    r"\bMedical Record\s*#?\s*(\d{6,12})\b",
]
_SAUDI_ID = r"\b[12]\d{9}\b"
_IQAMA = r"\b2\d{9}\b"
_AMKA = r"\b\d{11}\b"
_SSN = r"\b\d{3}-\d{2}-\d{4}\b"
_EMAIL = r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
_PHONE = r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b|\+?\d{10,14}\b"
_DATE = (
    r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b"
)
_ADDRESS = r"\b\d{1,5}\s+[A-Za-z0-9.'\-\s]+(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Lane|Dr)\b"


@dataclass(frozen=True)
class TextDeidResult:
    text: str
    date_shift_days: int
    entities_removed: int


def _patient_shift_days(patient_key: str) -> int:
    digest = hashlib.sha256(patient_key.encode("utf-8")).hexdigest()
    raw = int(digest[:8], 16)
    # Safe harbor date shift: bounded offset, stable per synthetic patient key.
    return (raw % 3650) - 1825


def _shift_date_token(token: str, shift_days: int) -> str:
    from datetime import datetime, timedelta

    token_stripped = token.strip()
    formats = (
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%d/%m/%Y",
        "%m-%d-%Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%B %d %Y",
        "%b %d %Y",
    )
    for fmt in formats:
        try:
            dt = datetime.strptime(token_stripped, fmt)
            return (dt + timedelta(days=shift_days)).strftime(fmt)
        except ValueError:
            continue
    return "<DATE>"


def _regex_redact(text: str, patient_key: str) -> TextDeidResult:
    shift = _patient_shift_days(patient_key)
    count = 0
    out = text

    def sub_count(pattern: str, repl: str, flags: int = 0) -> None:
        nonlocal out, count
        new_out, n = re.subn(pattern, repl, out, flags=flags)
        out = new_out
        count += n

    for gaz_name in arabic_gazetteer_names():
        if gaz_name in out:
            occurrences = out.count(gaz_name)
            out = out.replace(gaz_name, "<PERSON>")
            count += occurrences

    for pat in _MRN_PATTERNS:
        sub_count(pat, "<MRN>", flags=re.IGNORECASE)
    sub_count(_SSN, "<US_SSN>")
    sub_count(_SAUDI_ID, "<SA_ID>")
    sub_count(_IQAMA, "<IQAMA>")
    sub_count(_AMKA, "<AMKA>")
    sub_count(_EMAIL, "<EMAIL>")
    sub_count(_PHONE, "<PHONE>")
    sub_count(_ADDRESS, "<ADDRESS>")

    def _date_repl(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return _shift_date_token(match.group(0), shift)

    out = re.sub(_DATE, _date_repl, out, flags=re.IGNORECASE)
    return TextDeidResult(text=out, date_shift_days=shift, entities_removed=count)


def _build_presidio_registry():
    from presidio_analyzer import Pattern, PatternRecognizer

    patterns_map: Dict[str, List[Pattern]] = {
        "MRN": [Pattern(name=f"mrn_{i}", regex=p, score=0.9) for i, p in enumerate(_MRN_PATTERNS)],
        "SA_NATIONAL_ID": [Pattern(name="sa_id", regex=_SAUDI_ID, score=0.9)],
        "IQAMA": [Pattern(name="iqama", regex=_IQAMA, score=0.9)],
        "GREEK_AMKA": [Pattern(name="amka", regex=_AMKA, score=0.85)],
        "US_SSN": [Pattern(name="ssn", regex=_SSN, score=0.95)],
        "EMAIL_ADDRESS": [Pattern(name="email", regex=_EMAIL, score=0.9)],
        "PHONE_NUMBER": [Pattern(name="phone", regex=_PHONE, score=0.85)],
        "LOCATION": [Pattern(name="street", regex=_ADDRESS, score=0.75)],
        "DATE_TIME": [Pattern(name="date", regex=_DATE, score=0.8)],
    }
    recognizers = []
    for entity, patterns in patterns_map.items():
        recognizers.append(
            PatternRecognizer(supported_entity=entity, patterns=patterns, supported_language="en")
        )
    gazetteer = arabic_gazetteer_names()
    if gazetteer:
        ar_patterns = [
            Pattern(name=f"ar_name_{idx}", regex=re.escape(name), score=0.92)
            for idx, name in enumerate(gazetteer)
            if name
        ]
        if ar_patterns:
            recognizers.append(
                PatternRecognizer(
                    supported_entity="PERSON",
                    patterns=ar_patterns,
                    supported_language="ar",
                )
            )
    return recognizers


def _presidio_engines():
    import spacy
    from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
    from presidio_analyzer.nlp_engine import SpacyNlpEngine
    from presidio_anonymizer import AnonymizerEngine
    from presidio_anonymizer.entities import OperatorConfig

    try:
        nlp = spacy.load("en_core_web_sm")
    except OSError:
        nlp = spacy.blank("en")
    nlp_engine = SpacyNlpEngine(models=[{"lang_code": "en", "model_name": "en"}], nlp=nlp)
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(nlp_engine=nlp_engine)
    for rec in _build_presidio_registry():
        registry.add_recognizer(rec)
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=nlp_engine, supported_languages=["en", "ar"])
    anonymizer = AnonymizerEngine()
    operators = {
        "DEFAULT": OperatorConfig("replace", {"new_value": "<{entity_type}>"}),
        "DATE_TIME": OperatorConfig("custom", {"lambda": "date_shift"}),
    }
    return analyzer, anonymizer, operators


def _presidio_deidentify(text: str, *, patient_key: str, language: str) -> TextDeidResult:
    shift = _patient_shift_days(patient_key)
    analyzer, anonymizer, _operators = _presidio_engines()
    lang = "ar" if re.search(r"[\u0600-\u06FF]", text) else (language or "en")
    results = analyzer.analyze(text=text, language=lang)
    anonymized = anonymizer.anonymize(
        text=text,
        analyzer_results=results,
        operators={
            "DEFAULT": {"type": "replace", "new_value": "<{entity_type}>"},
        },
    )
    out = anonymized.text
    for entity in results:
        if entity.entity_type == "DATE_TIME":
            original = text[entity.start : entity.end]
            replaced = _shift_date_token(original, shift)
            out = out.replace(original, replaced, 1)
    # Second pass for custom patterns Presidio may miss on blank spacy models.
    merged = _regex_redact(out, patient_key)
    return TextDeidResult(
        text=merged.text,
        date_shift_days=shift,
        entities_removed=len(results) + merged.entities_removed,
    )


def deidentify_clinical_text(
    text: str,
    *,
    patient_key: str,
    language: str = "en",
) -> TextDeidResult:
    if not str(text or "").strip():
        raise ValueError("text required")
    if not str(patient_key or "").strip():
        raise ValueError("patient_key required for date-shift consistency")
    try:
        return _presidio_deidentify(text, patient_key=patient_key, language=language)
    except Exception:
        return _regex_redact(text, patient_key)


def residual_identifier_scan(text: str, *, language: str = "en") -> Tuple[bool, List[str], List[float]]:
    """Re-run analyzer; any high-confidence identifier fails the residual check."""
    suspects: List[str] = []
    scores: List[float] = []
    try:
        analyzer, _, _ = _presidio_engines()
        lang = "ar" if re.search(r"[\u0600-\u06FF]", text) else language
        for hit in analyzer.analyze(text=text, language=lang):
            if hit.score >= _HIGH_CONFIDENCE:
                suspects.append(hit.entity_type)
                scores.append(float(hit.score))
    except Exception:
        probe = _regex_redact(text, patient_key="residual_probe")
        if probe.entities_removed:
            suspects.append("REGEX_FALLBACK")
            scores.append(0.9)
    return (len(suspects) == 0, suspects, scores)


def tool_versions() -> Dict[str, str]:
    versions = {_TOOL_VERSION_KEY: "unknown"}
    try:
        import presidio_analyzer

        versions[_TOOL_VERSION_KEY] = getattr(presidio_analyzer, "__version__", "unknown")
    except Exception:
        pass
    versions["medx_text_deid_config"] = (
        TEXT_DEID_CONFIG_PATH.name if TEXT_DEID_CONFIG_PATH.is_file() else "inline"
    )
    return versions


def config_sha256() -> str:
    if TEXT_DEID_CONFIG_PATH.is_file():
        return hashlib.sha256(TEXT_DEID_CONFIG_PATH.read_bytes()).hexdigest()
    return hashlib.sha256(b"medx.text.deid.v1").hexdigest()
