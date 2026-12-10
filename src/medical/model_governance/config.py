"""Load MG-05 provider registry YAML — fail closed when policy file is missing in production paths."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml

_REPO = Path(__file__).resolve().parents[3]
_MG05_PATH = _REPO / "configs" / "medical" / "medx_model_providers_mg05_v1.yaml"


@lru_cache(maxsize=1)
def load_mg05_providers_doc() -> Dict[str, Any]:
    if not _MG05_PATH.is_file():
        return {}
    data = yaml.safe_load(_MG05_PATH.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def list_mg05_providers() -> List[Dict[str, Any]]:
    doc = load_mg05_providers_doc()
    rows = doc.get("providers") or []
    return [r for r in rows if isinstance(r, dict)]


def mg05_producer_bindings() -> Dict[str, Dict[str, Any]]:
    doc = load_mg05_providers_doc()
    raw = doc.get("producer_bindings") or {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)}


def clear_mg05_cache() -> None:
    load_mg05_providers_doc.cache_clear()