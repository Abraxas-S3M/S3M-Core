"""Canonical R2 vault tier prefixes for Sovereign Nine acquisition and active staging.

Tactical context:
    Separates quarantine-original weights (immutable evidence) from versioned
    approved/runtime tiers so promotion never overwrites publisher artifacts.
    Project Tigon paths remain forbidden via catalog policy — not mapped here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, SovereignNineModelEntry


@dataclass(frozen=True)
class VaultTierPrefixes:
    """Object-storage prefixes under the shared s3m-core-models root."""

    manifests: str
    quarantine_original: str
    security_reports: str
    approved: str
    runtime: str
    evaluation_results: str


def tier_prefixes(catalog: SovereignNineCatalog) -> VaultTierPrefixes:
    root = catalog.root_prefix.rstrip("/")
    return VaultTierPrefixes(
        manifests=f"{root}/00-manifests/",
        quarantine_original=f"{root}/01-quarantine-original/",
        security_reports=f"{root}/02-security-reports/",
        approved=f"{root}/03-approved/",
        runtime=f"{root}/04-runtime/",
        evaluation_results=f"{root}/05-evaluation-results/",
    )


def quarantine_prefix_for(entry: SovereignNineModelEntry) -> str:
    """Preserve verified quarantine location (existing R2 or standard tree)."""
    return entry.existing_r2_prefix or entry.quarantine_prefix


def approved_version_prefix(catalog: SovereignNineCatalog, entry: SovereignNineModelEntry, version_tag: str) -> str:
    """Versioned approved tier — promoted copies only, never replaces 01-quarantine-original."""
    tiers = tier_prefixes(catalog)
    slug = entry.r2_slug.strip("/")
    tag = (version_tag or "v0").strip().strip("/")
    return f"{tiers.approved}{slug}/{tag}/"


def runtime_version_prefix(catalog: SovereignNineCatalog, entry: SovereignNineModelEntry, version_tag: str) -> str:
    """GPU runtime staging prefix (configs + health probes), not live /opt/s3m."""
    tiers = tier_prefixes(catalog)
    slug = entry.r2_slug.strip("/")
    tag = (version_tag or "v0").strip().strip("/")
    return f"{tiers.runtime}{slug}/{tag}/"


def model_vault_map(catalog: SovereignNineCatalog, version_tag: str = "v1") -> Dict[str, Dict[str, str]]:
    """Summarize vault coordinates per model_id for registry sync (read-only)."""
    tiers = tier_prefixes(catalog)
    out: Dict[str, Dict[str, str]] = {}
    for entry in catalog.models:
        out[entry.model_id] = {
            "quarantine_original": quarantine_prefix_for(entry),
            "approved": approved_version_prefix(catalog, entry, version_tag),
            "runtime": runtime_version_prefix(catalog, entry, version_tag),
            "manifests_bucket": tiers.manifests,
        }
    return out