"""Local crosswalk tables — synthetic slices until operator bulk packs land."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

_REPO = Path(__file__).resolve().parents[3]
_CROSSWALK_PATH = _REPO / "fixtures" / "medical" / "terminology" / "crosswalks.json"


def _load() -> dict:
    return json.loads(_CROSSWALK_PATH.read_text(encoding="utf-8"))


def translate_static(
    code: str,
    from_system: str,
    to_system: str,
) -> Tuple[List[Dict[str, str]], bool]:
    """Return target rows [{code, display}] and ambiguity flag."""
    doc = _load()
    key = f"{from_system}|{to_system}"
    mapping = doc.get("mappings", {}).get(key) or {}
    targets = mapping.get(code) or mapping.get(code.upper()) or mapping.get(code.lower())
    if not targets:
        return [], False
    if isinstance(targets, dict):
        return [targets], False
    if isinstance(targets, list):
        rows = [t for t in targets if isinstance(t, dict)]
        return rows, len(rows) > 1
    return [], False
