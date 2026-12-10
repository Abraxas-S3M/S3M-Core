"""Synthetic FHIR fixture page catalog for MEDX hospital staging rehearsal."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

_REPO = Path(__file__).resolve().parents[3]
_FHIR_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "fhir"


@dataclass(frozen=True)
class FixturePage:
    page_id: str
    sequence: int
    cursor_after: Optional[str]
    envelope: Dict[str, Any]


@dataclass(frozen=True)
class FixtureCatalog:
    catalog_version: str
    trusted_source_id: str
    source_adapter_id: str
    pages: List[FixturePage]
    capability_statement: Optional[Dict[str, Any]] = None

    def page_by_cursor(self, cursor: Optional[str]) -> Optional[FixturePage]:
        if not self.pages:
            return None
        token = (cursor or "").strip()
        if not token or token == "cursor-start":
            return self.pages[0]
        for idx, page in enumerate(self.pages):
            if page.page_id == token:
                return page
            if page.cursor_after == token and idx + 1 < len(self.pages):
                return self.pages[idx + 1]
        return None

    def resolve_next_cursor(self, page: FixturePage) -> Optional[str]:
        return page.cursor_after


def load_fixture_catalog(catalog_path: str | Path) -> FixtureCatalog:
    path = Path(catalog_path)
    if not path.is_absolute():
        path = _REPO / path
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("catalog must be object")
    pages: List[FixturePage] = []
    for item in raw.get("pages") or []:
        if not isinstance(item, dict):
            continue
        fixture_rel = str(item.get("envelope_fixture") or "")
        env_path = _FHIR_FIXTURE_ROOT / fixture_rel
        envelope = json.loads(env_path.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict):
            raise ValueError(f"envelope fixture must be object: {env_path}")
        pages.append(
            FixturePage(
                page_id=str(item.get("page_id") or ""),
                sequence=int(item.get("sequence") or 0),
                cursor_after=(str(item["cursor_after"]) if item.get("cursor_after") else None),
                envelope=envelope,
            )
        )
    pages.sort(key=lambda p: p.sequence)
    capability: Optional[Dict[str, Any]] = None
    cap_rel = str(raw.get("capability_fixture") or "").strip()
    if cap_rel:
        cap_path = _FHIR_FIXTURE_ROOT / cap_rel
        cap_raw = json.loads(cap_path.read_text(encoding="utf-8"))
        capability = cap_raw if isinstance(cap_raw, dict) else None
    return FixtureCatalog(
        catalog_version=str(raw.get("catalog_version") or "1"),
        trusted_source_id=str(raw.get("trusted_source_id") or ""),
        source_adapter_id=str(raw.get("source_adapter_id") or ""),
        pages=pages,
        capability_statement=capability,
    )


def catalog_from_mapping(data: Mapping[str, Any]) -> FixtureCatalog:
    path = data.get("catalog_path")
    if not path:
        raise ValueError("missing catalog_path")
    return load_fixture_catalog(str(path))