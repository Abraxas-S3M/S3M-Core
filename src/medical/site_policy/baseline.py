"""Load site policy release baseline and seed content digests from on-disk YAML fixtures."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping

import yaml

from src.medical.site_policy.capabilities import SitePolicyCapability

_REPO = Path(__file__).resolve().parents[3]
_BASELINE_PATH = _REPO / "configs" / "medical" / "medx_site_policy_release_baseline_v1.yaml"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def load_site_policy_baseline(path_str: str | None = None) -> Dict[str, Any]:
    path = Path(path_str) if path_str else _BASELINE_PATH
    if not path.is_file():
        raise FileNotFoundError(f"site policy baseline missing: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("site policy baseline must be a mapping")
    return raw


def clear_site_policy_baseline_cache() -> None:
    load_site_policy_baseline.cache_clear()  # type: ignore[attr-defined]


def catalog_entry(capability: SitePolicyCapability) -> Dict[str, Any]:
    doc = load_site_policy_baseline()
    catalog = doc.get("capabilities_catalog") or {}
    block = catalog.get(capability.value) or {}
    return dict(block) if isinstance(block, dict) else {}


def load_baseline_capability_content(capability: SitePolicyCapability) -> Dict[str, Any]:
    """Read the catalog's primary config file for a capability."""
    entry = catalog_entry(capability)
    rel = str(entry.get("config_path") or "")
    path = _REPO / rel
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return dict(data) if isinstance(data, dict) else {}


def baseline_content_digest(capability: SitePolicyCapability) -> str:
    entry = catalog_entry(capability)
    rel = str(entry.get("config_path") or "")
    path = _REPO / rel
    if path.is_file():
        return _sha256_file(path)
    return ""


def supported_sites() -> tuple[str, ...]:
    doc = load_site_policy_baseline()
    sites = doc.get("supported_sites") or []
    return tuple(str(s) for s in sites)


def migration_default(capability: SitePolicyCapability) -> str:
    doc = load_site_policy_baseline()
    defaults = doc.get("in_flight_migration_defaults") or {}
    return str(defaults.get(capability.value) or "carry_forward")


def seed_site_bindings_with_digests() -> Dict[str, Any]:
    """Return baseline site_bindings with content_digest resolved from fixture files."""
    doc = load_site_policy_baseline()
    bindings = doc.get("site_bindings") or {}
    out: Dict[str, Any] = {}
    for site_id, site_block in bindings.items():
        if not isinstance(site_block, dict):
            continue
        caps_out: Dict[str, Any] = {}
        caps = site_block.get("capabilities") or {}
        for cap_name, cap_block in caps.items():
            if not isinstance(cap_block, dict):
                continue
            try:
                cap = SitePolicyCapability(cap_name)
            except ValueError:
                continue
            digest = baseline_content_digest(cap)
            caps_out[cap_name] = {
                **cap_block,
                "content_digest": digest or cap_block.get("content_digest"),
            }
        out[str(site_id)] = {
            "release_reference_id": site_block.get("release_reference_id"),
            "capabilities": caps_out,
        }
    return out


def baseline_release_family() -> str:
    return str(load_site_policy_baseline().get("release_family") or "medx.site_policy_release")