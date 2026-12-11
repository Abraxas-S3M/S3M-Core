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
_FHIR_BACKEND_PATH = _REPO / "configs" / "medical" / "medx_fhir_backend.yaml"
_UPSTREAM_AUDITS_PATH = _REPO / "configs" / "medical" / "medx_upstream_audits.yaml"
_TASK_ROUTER_PATH = _REPO / "configs" / "medical" / "medx_task_router.yaml"
_MODEL_ROUTING_PATH = _REPO / "configs" / "medical" / "medx_model_routing.yaml"
_GATEWAY_CATALOG_PATH = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"
_MG06_EVAL_PATH = _REPO / "configs" / "medical" / "medx_model_gateway_eval_mg06.yaml"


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


@lru_cache(maxsize=1)
def load_inference_providers_config() -> Dict[str, Any]:
    """Raw MEDX provider catalog excerpt from medx_model_gateway.yaml."""
    doc = _load_yaml(_GATEWAY_CATALOG_PATH)
    providers = doc.get("providers") or {}
    return {"version": 1, "domain": "medx", "providers": providers if isinstance(providers, dict) else {}}


@lru_cache(maxsize=1)
def load_task_router_config() -> Dict[str, Any]:
    return _load_yaml(_TASK_ROUTER_PATH)


@lru_cache(maxsize=1)
def load_model_routing_config() -> Dict[str, Any]:
    return _load_yaml(_MODEL_ROUTING_PATH)


@lru_cache(maxsize=1)
def load_model_gateway_eval_mg06() -> Dict[str, Any]:
    return _load_yaml(_MG06_EVAL_PATH)


def list_catalog_models() -> List[Dict[str, Any]]:
    doc = load_sources_catalog()
    models = doc.get("models") or []
    return [m for m in models if isinstance(m, dict)]


def list_source_repos() -> List[Dict[str, Any]]:
    doc = load_sources_catalog()
    repos = doc.get("source_repos") or []
    return [r for r in repos if isinstance(r, dict)]


@lru_cache(maxsize=1)
def load_fhir_backend_config() -> Dict[str, Any]:
    return _load_yaml(_FHIR_BACKEND_PATH)


def clear_fhir_backend_config_cache() -> None:
    """Clear cached FHIR backend YAML after tests or env overrides."""
    load_fhir_backend_config.cache_clear()  # type: ignore[attr-defined]


@lru_cache(maxsize=1)
def load_upstream_audits_doc() -> Dict[str, Any]:
    return _load_yaml(_UPSTREAM_AUDITS_PATH)


def list_upstream_audits() -> List[Dict[str, Any]]:
    doc = load_upstream_audits_doc()
    rows = doc.get("audits") or []
    return [r for r in rows if isinstance(r, dict)]
