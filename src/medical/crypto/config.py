"""Load MEDX crypto policy from configs/medical/medx_crypto.yaml."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

_CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "medical" / "medx_crypto.yaml"


@dataclass(frozen=True)
class TenantKeyRef:
    backend: str
    key_id: str
    kek_version: str


@dataclass(frozen=True)
class MedxCryptoConfig:
    fips_required: bool
    default_tenant_id: str
    tenant_key_mapping: Dict[str, TenantKeyRef]
    kms_backends: Dict[str, Dict[str, Any]]
    field_encryption_rules: Dict[str, Dict[str, Any]]


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    if not isinstance(doc, dict):
        raise ValueError(f"MEDX crypto config must be a mapping: {path}")
    return doc


def load_medx_crypto_config(path: Optional[Path] = None) -> MedxCryptoConfig:
    raw = _load_yaml(path or _CONFIG_PATH)
    mapping_raw = raw.get("tenant_key_mapping") or {}
    tenant_map: Dict[str, TenantKeyRef] = {}
    for tenant_id, spec in mapping_raw.items():
        if not isinstance(spec, dict):
            continue
        tenant_map[str(tenant_id)] = TenantKeyRef(
            backend=str(spec.get("backend") or "fake_kms"),
            key_id=str(spec.get("key_id") or ""),
            kek_version=str(spec.get("kek_version") or "1"),
        )
    return MedxCryptoConfig(
        fips_required=bool(raw.get("fips_required", False)),
        default_tenant_id=str(raw.get("default_tenant_id") or "synthetic-tenant-a"),
        tenant_key_mapping=tenant_map,
        kms_backends=dict(raw.get("kms_backends") or {}),
        field_encryption_rules=dict(raw.get("field_encryption") or {}),
    )


@lru_cache(maxsize=1)
def get_medx_crypto_config() -> MedxCryptoConfig:
    return load_medx_crypto_config()


def reset_medx_crypto_config_cache() -> None:
    get_medx_crypto_config.cache_clear()


def tenant_key_ref(tenant_id: str, config: Optional[MedxCryptoConfig] = None) -> TenantKeyRef:
    cfg = config or get_medx_crypto_config()
    ref = cfg.tenant_key_mapping.get(tenant_id)
    if ref is None:
        raise KeyError(f"no customer-managed key mapping for tenant {tenant_id!r}")
    return ref


def field_encryption_enabled(
    store: str,
    tenant_id: str,
    config: Optional[MedxCryptoConfig] = None,
) -> bool:
    cfg = config or get_medx_crypto_config()
    rule = cfg.field_encryption_rules.get(store) or {}
    tenants = rule.get("enabled_for_tenants") or []
    return str(tenant_id) in {str(t) for t in tenants}


def config_fingerprint(config: Optional[MedxCryptoConfig] = None) -> str:
    cfg = config or get_medx_crypto_config()
    payload = {
        "fips_required": cfg.fips_required,
        "default_tenant_id": cfg.default_tenant_id,
        "tenant_key_mapping": {
            k: {"backend": v.backend, "key_id": v.key_id, "kek_version": v.kek_version}
            for k, v in sorted(cfg.tenant_key_mapping.items())
        },
    }
    return json.dumps(payload, sort_keys=True)
