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
    try:
        from src.medical.terminology.service import get_terminology_service  # type: ignore[import-not-found]

        svc = get_terminology_service()

        class _Adapter:
            def map_text_to_hpo(self, text: str) -> Optional[str]:
                hits = svc.map_free_text(system="hpo", text=text)
                if hits:
                    return str(hits[0].get("code") or hits[0].get("concept_id") or "")
                return None

            def resolve_icd11(self, code: str) -> Optional[str]:
                return svc.normalize(system="icd11", code=code)

        return _Adapter()
    except ImportError:
        return FixtureTerminologyPort()
