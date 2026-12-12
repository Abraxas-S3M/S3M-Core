"""ICD-11 / HPO coding port — uses MX-48 TerminologyService when present, else fixture map."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Protocol

import json

_REPO = Path(__file__).resolve().parents[3]
_SLICE_MAP = _REPO / "fixtures" / "medical" / "disease_knowledge" / "slice" / "symptom_to_hpo.json"


class TerminologyPort(Protocol):
    def map_text_to_hpo(self, text: str) -> Optional[str]: ...

    def resolve_icd11(self, code: str) -> Optional[str]: ...


class FixtureTerminologyPort:
    """Synthetic mapping until src/medical/terminology (MX-48) is on main."""

    def __init__(self, map_path: Path | None = None) -> None:
        path = map_path or _SLICE_MAP
        self._map = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def map_text_to_hpo(self, text: str) -> Optional[str]:
        key = text.strip().lower()
        return self._map.get(key)

    def resolve_icd11(self, code: str) -> Optional[str]:
        return code.strip() or None


def get_terminology_port() -> TerminologyPort:
    """Prefer the MX-48 TerminologyService (search/lookup); fall back to the fixture map per call."""
    fallback = FixtureTerminologyPort()
    try:
        from src.medical.terminology.service import get_terminology_service

        svc = get_terminology_service()
    except ImportError:
        return fallback

    class _Adapter:
        def map_text_to_hpo(self, text: str) -> Optional[str]:
            curated = fallback.map_text_to_hpo(text)
            if curated:
                return curated
            try:
                hits = svc.search("hpo", text)
            except Exception:  # offline/stale terminology must not break ranking
                hits = []
            needle = text.strip().lower()
            for hit in hits:
                names = [str(getattr(hit, "display", "") or "")] + [str(x) for x in (getattr(hit, "synonyms", None) or [])]
                if needle and any(needle == n.strip().lower() or needle in n.strip().lower() for n in names if n):
                    code = str(getattr(hit, "code", "") or "")
                    if code:
                        return code
            return None

        def resolve_icd11(self, code: str) -> Optional[str]:
            try:
                concept = svc.lookup("icd11", code)
            except Exception:
                concept = None
            if concept is not None and getattr(concept, "code", None):
                return str(concept.code)
            return fallback.resolve_icd11(code)

    return _Adapter()
