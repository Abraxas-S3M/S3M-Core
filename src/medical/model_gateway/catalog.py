"""Single MEDX provider catalog — sourced from medx_model_gateway.yaml."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional

import yaml

if TYPE_CHECKING:
    from src.medical.inference_providers.models import ProviderCatalogDocument, ProviderEntry
    from src.medical.model_gateway.policy import ProviderConfig

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_GATEWAY_PATH = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"
_LEGACY_INFERENCE_PATH = _REPO / "configs" / "medical" / "medx_inference_providers.yaml"
_MG05_LEGACY_PATH = _REPO / "configs" / "medical" / "medx_model_providers_mg05_v1.yaml"

_ENV_GATEWAY_PATH = "S3M_MEDX_MODEL_GATEWAY_CONFIG"


def gateway_catalog_path() -> Path:
    return Path(os.environ.get(_ENV_GATEWAY_PATH, str(_DEFAULT_GATEWAY_PATH)).strip())


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def assert_no_duplicate_provider_ids_across_files(*, gateway_doc: Mapping[str, Any]) -> None:
    """Reject split catalogs — provider ids must exist only in medx_model_gateway.yaml."""
    from src.medical.inference_providers.errors import MedxProviderConfigError

    gateway_providers = gateway_doc.get("providers") or {}
    if not isinstance(gateway_providers, dict):
        raise MedxProviderConfigError("gateway providers must be a mapping")

    legacy = _load_yaml(_LEGACY_INFERENCE_PATH)
    legacy_providers = legacy.get("providers") or {}
    if isinstance(legacy_providers, dict) and legacy_providers:
        overlap = set(gateway_providers.keys()) & {str(k) for k in legacy_providers.keys()}
        if overlap:
            raise MedxProviderConfigError(
                f"duplicate provider catalog ids in legacy inference yaml: {sorted(overlap)}"
            )

    catalog_ids: Dict[str, str] = {}
    for pid, pdata in gateway_providers.items():
        if not isinstance(pdata, dict):
            continue
        cid = str(pdata.get("catalog_id") or pid).strip()
        if cid in catalog_ids and catalog_ids[cid] != str(pid):
            raise MedxProviderConfigError(f"duplicate catalog_id {cid!r} across gateway providers")
        catalog_ids[cid] = str(pid)

    mg05_legacy = _load_yaml(_MG05_LEGACY_PATH)
    if mg05_legacy.get("providers"):
        raise MedxProviderConfigError(
            "medx_model_providers_mg05_v1.yaml must be folded into medx_model_gateway.yaml (mg05_admin)"
        )


def load_gateway_raw_doc(*, path: Optional[Path] = None) -> Dict[str, Any]:
    from src.medical.inference_providers.errors import MedxProviderConfigError

    cfg_path = path or gateway_catalog_path()
    doc = _load_yaml(cfg_path)
    if not doc:
        raise MedxProviderConfigError(f"missing or empty gateway catalog: {cfg_path}")
    assert_no_duplicate_provider_ids_across_files(gateway_doc=doc)
    return doc


def load_gateway_provider_configs(*, path: Optional[Path] = None) -> Dict[str, ProviderConfig]:
    from src.medical.model_gateway.policy import _parse_provider

    doc = load_gateway_raw_doc(path=path)
    providers: Dict[str, ProviderConfig] = {}
    for pid, pdata in (doc.get("providers") or {}).items():
        if isinstance(pdata, dict):
            providers[str(pid)] = _parse_provider(str(pid), pdata)
    return providers


def load_mg05_admin_doc(*, path: Optional[Path] = None) -> Dict[str, Any]:
    doc = load_gateway_raw_doc(path=path)
    section = doc.get("mg05_admin") or {}
    return dict(section) if isinstance(section, dict) else {}


def _residency_label(provider: ProviderConfig) -> str:
    conn = provider.connection or {}
    if conn.get("region"):
        return str(conn["region"])
    if provider.data_residency:
        return sorted(provider.data_residency)[0]
    return "UNKNOWN"


def _legacy_connection(provider: ProviderConfig) -> Dict[str, Any]:
    conn = dict(provider.connection or {})
    if provider.base_url and "base_url" not in conn:
        conn["base_url"] = provider.base_url
    if provider.default_model and "default_model" not in conn:
        conn["default_model"] = provider.default_model
    if provider.api_key_env and "auth_env" not in conn:
        conn["auth_env"] = provider.api_key_env
    return conn


def legacy_entry_from_provider(provider_id: str, provider: ProviderConfig) -> tuple[str, ProviderEntry]:
    """Project one gateway provider into inference-era catalog_id + ProviderEntry."""
    from src.medical.inference_providers.models import ProviderEntry, ProviderPricing

    catalog_id = str(provider.catalog_id or provider_id).strip()
    pricing = ProviderPricing(
        input_per_mtok_usd=None,
        output_per_mtok_usd=None,
    )
    allowed = [dc.value for dc in sorted(provider.allowed_data_classes, key=lambda c: c.value)]
    entry = ProviderEntry(
        adapter=provider.adapter or None,  # type: ignore[arg-type]
        enabled=provider.enabled,
        allowed_data_classes=allowed,
        baa_executed=provider.baa_executed,
        zero_data_retention=provider.zero_data_retention,
        residency=_residency_label(provider),
        denylisted=provider.denylisted,
        denylist_reason=provider.denylist_reason or None,
        pricing=pricing,
        connection=_legacy_connection(provider),
    )
    return catalog_id, entry


_LEGACY_BENCH_KEYS = frozenset(
    {
        "deepseek",
        "deepseek_self_hosted",
    }
)


def legacy_catalog_document(*, path: Optional[Path] = None) -> ProviderCatalogDocument:
    from src.medical.inference_providers.errors import MedxProviderConfigError
    from src.medical.inference_providers.models import ProviderCatalogDocument, ProviderEntry

    configs = load_gateway_provider_configs(path=path)
    legacy_providers: Dict[str, ProviderEntry] = {}
    for pid, cfg in sorted(configs.items()):
        if not cfg.catalog_id and pid not in _LEGACY_BENCH_KEYS:
            continue
        catalog_id, entry = legacy_entry_from_provider(pid, cfg)
        legacy_providers[catalog_id] = entry
    if not legacy_providers:
        raise MedxProviderConfigError("gateway catalog produced empty legacy inference projection")
    return ProviderCatalogDocument(version=1, domain="medx", providers=legacy_providers)


@dataclass(frozen=True)
class MedxGatewayProviderCatalog:
    source_path: Path
    providers: Dict[str, Any]

    def provider_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.providers.keys()))

    def get(self, provider_id: str) -> Optional[Any]:
        return self.providers.get(provider_id)

    def summary(self) -> Dict[str, Any]:
        rows = []
        for provider_id, entry in sorted(self.providers.items()):
            rows.append(
                {
                    "provider_id": provider_id,
                    "catalog_id": entry.catalog_id or provider_id,
                    "adapter": entry.adapter,
                    "enabled": entry.enabled,
                    "denylisted": entry.denylisted,
                    "data_residency": sorted(entry.data_residency),
                    "allowed_data_classes": [
                        dc.value for dc in sorted(entry.allowed_data_classes, key=lambda c: c.value)
                    ],
                    "baa_executed": entry.baa_executed,
                    "zero_data_retention": entry.zero_data_retention,
                }
            )
        return {
            "policy_version": "medx.model_gateway.catalog",
            "domain": "medx",
            "source_path": str(self.source_path),
            "providers": rows,
        }


def load_gateway_provider_catalog(*, path: Optional[Path] = None) -> MedxGatewayProviderCatalog:
    cfg_path = path or gateway_catalog_path()
    providers = load_gateway_provider_configs(path=cfg_path)
    return MedxGatewayProviderCatalog(source_path=cfg_path, providers=providers)


def reset_gateway_provider_catalog_cache() -> None:
    load_gateway_provider_catalog_cached.cache_clear()


@lru_cache(maxsize=4)
def load_gateway_provider_catalog_cached() -> MedxGatewayProviderCatalog:
    return load_gateway_provider_catalog()