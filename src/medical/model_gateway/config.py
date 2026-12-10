"""Engine transport excerpts from medx_model_gateway.yaml."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml

_REPO = Path(__file__).resolve().parents[3]
_GATEWAY_PATH = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def load_gateway_doc() -> Dict[str, Any]:
    return _load_yaml(_GATEWAY_PATH)


def engine_transport(engine_id: str) -> Dict[str, Any]:
    doc = load_gateway_doc()
    transports = doc.get("engine_transports") or {}
    if not isinstance(transports, dict):
        return {}
    entry = transports.get(engine_id)
    return dict(entry) if isinstance(entry, dict) else {}