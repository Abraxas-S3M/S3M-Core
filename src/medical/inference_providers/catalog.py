"""Load and validate the MEDX inference provider YAML catalog."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import yaml

from src.medical.inference_providers.errors import MedxProviderConfigError
from src.medical.inference_providers.models import ProviderCatalogDocument, ProviderEntry

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_PATH = _REPO / "configs" / "medical" / "medx_inference_providers.yaml"

_ENV_CATALOG_PATH = "MEDX_INFERENCE_PROVIDERS_PATH"
_ENV_TENANT_OVERLAY = "MEDX_INFERENCE_TENANT_OVERLAY_PATH"
_ENV_PROVIDER_ENABLED_PREFIX = "MEDX_INFERENCE_PROVIDER_"
_ENV_PROVIDER_ENABLED_SUFFIX = "_ENABLED"


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def validate_catalog_document(raw: Mapping[str, Any]) -> ProviderCatalogDocument:
    try:
        return ProviderCatalogDocument.model_validate(dict(raw))
    except Exception as exc:  # pydantic ValidationError
        raise MedxProviderConfigError(str(exc)) from exc


def export_entry_json_schema() -> Dict[str, Any]:
    """JSON Schema for a single provider entry (used in config validation tests)."""
    return ProviderEntry.model_json_schema()


@dataclass(frozen=True)
class MedxProviderCatalog:
    document: ProviderCatalogDocument
    source_path: Path

    def get(self, provider_id: str) -> Optional[ProviderEntry]:
        return self.document.providers.get(provider_id)

    def provider_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.document.providers.keys()))

    def summary(self) -> Dict[str, Any]:
        rows = []
        for provider_id, entry in sorted(self.document.providers.items()):
            rows.append(
                {
                    "provider_id": provider_id,
                    "adapter": entry.adapter,
                    "enabled": entry.enabled,
                    "denylisted": entry.denylisted,
                    "residency": entry.residency,
                    "allowed_data_classes": list(entry.allowed_data_classes),
                    "baa_executed": entry.baa_executed,
                    "zero_data_retention": entry.zero_data_retention,
                }
            )
        return {
            "version": self.document.version,
            "domain": self.document.domain,
            "source_path": str(self.source_path),
            "providers": rows,
        }


def _merge_tenant_overlay(
    document: ProviderCatalogDocument, overlay_path: Optional[Path]
) -> ProviderCatalogDocument:
    if overlay_path is None or not overlay_path.is_file():
        return document
    overlay = _load_yaml(overlay_path)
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
    catalog_path = path or Path(os.environ.get(_ENV_CATALOG_PATH, str(_DEFAULT_PATH)))
    raw = _load_yaml(catalog_path)
    if not raw:
        raise MedxProviderConfigError(f"missing or empty provider catalog: {catalog_path}")
    document = validate_catalog_document(raw)

    overlay = tenant_overlay_path
    if overlay is None:
        overlay_env = os.environ.get(_ENV_TENANT_OVERLAY, "").strip()
        if overlay_env:
            overlay = Path(overlay_env)

    document = _merge_tenant_overlay(document, overlay)
    document = _apply_env_overrides(document, environ or os.environ)
    return MedxProviderCatalog(document=document, source_path=catalog_path)


def reset_provider_catalog_cache() -> None:
    load_provider_catalog_cached.cache_clear()


@lru_cache(maxsize=4)
def load_provider_catalog_cached() -> MedxProviderCatalog:
    return load_provider_catalog()