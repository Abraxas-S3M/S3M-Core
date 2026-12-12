"""Patterns and gazetteer tokens for PHI-free MEDX logging (synthetic fixtures only)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_MRN_RE = re.compile(r"\bMRN[-:]?\d{6,12}\b", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")
_DOB_RE = re.compile(r"\b(19|20)\d{2}[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_SYNTHETIC_PATIENT_RE = re.compile(r"\bsynthetic-patient-[a-z0-9_-]+\b", re.IGNORECASE)
_NOTE_FIELD_RE = re.compile(r'(?i)(clinical_note|free_text|note_body)\s*[:=]\s*[^\n]{8,}')


@lru_cache(maxsize=1)
def _gazetteer_names() -> tuple[str, ...]:
    paths = [
        Path("configs/medical/deid/arabic_names_gazetteer.txt"),
        Path("configs/medical/medx_hospital_idp_users.json"),
    ]
    names: list[str] = []
    gaz = paths[0]
    if gaz.is_file():
        for line in gaz.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                names.append(line)
    idp = paths[1]
    if idp.is_file():
        import json

        data = json.loads(idp.read_text(encoding="utf-8"))
        for entry in data.values():
            if isinstance(entry, dict):
                name = str(entry.get("name") or "").strip()
                if name:
                    names.append(name)
    return tuple(names)


def scrub_phi_surface(text: str) -> str:
    """Remove synthetic-PHI patterns from a log line or message."""
    if not text:
        return text
    out = text
    out = _MRN_RE.sub("[REDACTED-MRN]", out)
    out = _EMAIL_RE.sub("[REDACTED-EMAIL]", out)
    out = _PHONE_RE.sub("[REDACTED-PHONE]", out)
    out = _DOB_RE.sub("[REDACTED-DOB]", out)
    out = _SSN_RE.sub("[REDACTED-SSN]", out)
    out = _SYNTHETIC_PATIENT_RE.sub("[REDACTED-PATIENT]", out)
    out = _NOTE_FIELD_RE.sub(r"\1=[REDACTED-NOTE]", out)
    for name in _gazetteer_names():
        if name in out:
            out = out.replace(name, "[REDACTED-NAME]")
    return out


def contains_unscrubbed_phi(text: str) -> list[str]:
    """Return human-readable reasons if known synthetic PHI tokens remain (for pytest session guard)."""
    reasons: list[str] = []
    if _MRN_RE.search(text):
        reasons.append("mrn_pattern")
    if _EMAIL_RE.search(text):
        reasons.append("email_pattern")
    if _SYNTHETIC_PATIENT_RE.search(text):
        reasons.append("synthetic_patient_id")
    for name in _gazetteer_names():
        if name in text:
            reasons.append(f"gazetteer_name:{name[:12]}")
    return reasons
