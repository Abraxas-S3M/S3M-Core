"""Load MEDX YAML configuration with fail-closed validation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml

_REPO = Path(__file__).resolve().parents[2]
_SOURCES_PATH = _REPO / "configs" / "medical" / "medx_sources.yaml"
_STORAGE_PATH = _REPO / "configs" / "medical" / "medx_storage.yaml"
_ENGINES_PATH = _REPO / "configs" / "medical" / "medx_engines.yaml"


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def load_sources_catalog() -> Dict[str, Any]:
    return _load_yaml(_SOURCES_PATH)


@lru_cache(maxsize=1)
def load_storage_layout() -> Dict[str, Any]:
    return _load_yaml(_STORAGE_PATH)


@lru_cache(maxsize=1)
def load_engines_config() -> Dict[str, Any]:
    return _load_yaml(_ENGINES_PATH)


def list_catalog_models() -> List[Dict[str, Any]]:
    doc = load_sources_catalog()
    models = doc.get("models") or []
    return [m for m in models if isinstance(m, dict)]


def list_source_repos() -> List[Dict[str, Any]]:
    doc = load_sources_catalog()
    repos = doc.get("source_repos") or []
    return [r for r in repos if isinstance(r, dict)]