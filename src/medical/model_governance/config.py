"""Load MG-05 provider registry from medx_model_gateway.yaml — fail closed when policy file is missing."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List

@lru_cache(maxsize=1)
def load_mg05_providers_doc() -> Dict[str, Any]:
    from src.medical.model_gateway.catalog import load_mg05_admin_doc

    return load_mg05_admin_doc()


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
    from src.medical.model_gateway.catalog import reset_gateway_provider_catalog_cache

    load_mg05_providers_doc.cache_clear()
    reset_gateway_provider_catalog_cache()
