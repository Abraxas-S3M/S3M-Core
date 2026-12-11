"""Deprecated — MEDX provider catalog loads from medx_model_gateway.yaml (MX-02)."""

from __future__ import annotations

import os
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from src.medical.inference_providers.errors import MedxProviderConfigError
from src.medical.inference_providers.models import ProviderCatalogDocument, ProviderEntry
from dataclasses import dataclass


_ENV_CATALOG_PATH = "MEDX_INFERENCE_PROVIDERS_PATH"
_ENV_TENANT_OVERLAY = "MEDX_INFERENCE_TENANT_OVERLAY_PATH"
_ENV_PROVIDER_ENABLED_PREFIX = "MEDX_INFERENCE_PROVIDER_"
_ENV_PROVIDER_ENABLED_SUFFIX = "_ENABLED"

@dataclass(frozen=True)
class MedxProviderCatalog:
    """Legacy inference catalog view projected from medx_model_gateway.yaml."""

    document: ProviderCatalogDocument
    source_path: Path

    def get(self, provider_id: str) -> Optional[ProviderEntry]:
        return self.document.providers.get(provider_id)

    def provider_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.document.providers.keys()))

    def summary(self) -> Dict[str, Any]:
        from src.medical.model_gateway.catalog import load_gateway_provider_catalog

        return load_gateway_provider_catalog(path=self.source_path).summary()


def validate_catalog_document(raw: Mapping[str, Any]) -> ProviderCatalogDocument:
    try:
        return ProviderCatalogDocument.model_validate(dict(raw))
    except Exception as exc:  # pydantic ValidationError
        raise MedxProviderConfigError(str(exc)) from exc


def export_entry_json_schema() -> Dict[str, Any]:
    return ProviderEntry.model_json_schema()


def _merge_tenant_overlay(document: ProviderCatalogDocument, overlay_path: Optional[Path]) -> ProviderCatalogDocument:
    if overlay_path is None or not overlay_path.is_file():
        return document
    import yaml

    overlay = yaml.safe_load(overlay_path.read_text(encoding="utf-8")) or {}
    providers_overlay = overlay.get("providers") or {}
    if not isinstance(providers_overlay, dict):
        raise MedxProviderConfigError("tenant overlay providers must be a mapping")

    merged: Dict[str, Dict[str, Any]] = {}
    for pid, entry in document.providers.items():
        merged[pid] = entry.model_dump(mode="python")
    for pid, patch in providers_overlay.items():
        if not isinstance(patch, dict):
            raise MedxProviderConfigError(f"tenant overlay for {pid!r} must be a mapping")
        base = merged.get(pid)
        if base is None:
            raise MedxProviderConfigError(f"tenant overlay references unknown provider {pid!r}")
        if base.get("denylisted"):
            continue
        base.update(patch)
        merged[pid] = base
    return validate_catalog_document(
        {
            "version": document.version,
            "domain": document.domain,
            "providers": merged,
        }
    )


def _apply_env_overrides(document: ProviderCatalogDocument, environ: Mapping[str, str]) -> ProviderCatalogDocument:
    merged: Dict[str, Dict[str, Any]] = {
        pid: entry.model_dump(mode="python") for pid, entry in document.providers.items()
    }
    for pid, row in list(merged.items()):
        if row.get("denylisted"):
            continue
        key = f"{_ENV_PROVIDER_ENABLED_PREFIX}{pid.upper()}{_ENV_PROVIDER_ENABLED_SUFFIX}"
        if key in environ:
            val = environ[key].strip().lower()
            row["enabled"] = val in {"1", "true", "yes", "on"}
            merged[pid] = row
    return validate_catalog_document(
        {
            "version": document.version,
            "domain": document.domain,
            "providers": merged,
        }
    )


def load_provider_catalog(
    *,
    path: Optional[Path] = None,
    tenant_overlay_path: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> MedxProviderCatalog:
    from src.medical.model_gateway.catalog import (
        gateway_catalog_path,
        legacy_catalog_document,
        load_gateway_provider_catalog,
    )

    warnings.warn(
        "inference_providers.catalog.load_provider_catalog is deprecated; use model_gateway.catalog",
        DeprecationWarning,
        stacklevel=2,
    )
    catalog_path = path or Path(os.environ.get(_ENV_CATALOG_PATH, str(gateway_catalog_path())))
    _ = load_gateway_provider_catalog(path=catalog_path)
    document = legacy_catalog_document(path=catalog_path)

    overlay = tenant_overlay_path
    if overlay is None:
        overlay_env = os.environ.get(_ENV_TENANT_OVERLAY, "").strip()
        if overlay_env:
            overlay = Path(overlay_env)

    document = _merge_tenant_overlay(document, overlay)
    document = _apply_env_overrides(document, environ or os.environ)

    return MedxProviderCatalog(document=document, source_path=catalog_path)


def reset_provider_catalog_cache() -> None:
    from src.medical.model_gateway.catalog import reset_gateway_provider_catalog_cache

    load_provider_catalog_cached.cache_clear()
    reset_gateway_provider_catalog_cache()


@lru_cache(maxsize=4)
def load_provider_catalog_cached() -> MedxProviderCatalog:
    return load_provider_catalog()
