"""Load and validate MEDX deployment profiles — residency and egress posture at startup."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, FrozenSet, Mapping, Optional

import yaml

from src.medical.crypto.algorithms import MedxCryptoSuite

_PROFILE_ROOT = Path("configs/medical/deployment_profiles")
_ENV_PROFILE = "S3M_MEDX_DEPLOYMENT_PROFILE"
_DEFAULT_PROFILE_ID = "synthetic_demo"

_OUTBOUND_CATEGORIES = ("knowledge", "model_providers", "notifications")

# Sovereign / in-country regions used for cross-border checks (ISO-oriented codes).
_REGION_CODES = frozenset({"US", "KSA", "EU", "LOCAL", "US_GOV"})


class DeploymentProfileError(ValueError):
    """Invalid or inconsistent deployment profile."""


@dataclass(frozen=True)
class OutboundCategoryPolicy:
    """Allowlisted hosts and jurisdiction map for one egress category."""

    allowed_hosts: FrozenSet[str]
    host_regions: Mapping[str, str]

    def allows_host(self, host: str) -> bool:
        normalized = host.lower().strip()
        return normalized in self.allowed_hosts

    def host_region(self, host: str) -> Optional[str]:
        normalized = host.lower().strip()
        return self.host_regions.get(normalized) or self.host_regions.get(host)


@dataclass(frozen=True)
class DeploymentProfile:
    """Site deployment posture — selected by S3M_MEDX_DEPLOYMENT_PROFILE."""

    profile_id: str
    display_name: str
    data_region: str
    fips_required: bool
    minimum_crypto_suite: MedxCryptoSuite
    key_backend: str
    allowed_identity_methods: FrozenSet[str]
    log_sinks: tuple[str, ...]
    backup_targets: tuple[str, ...]
    inference_allowed: bool
    outbound: Mapping[str, OutboundCategoryPolicy]
    approved_transfer_mechanisms: FrozenSet[str]

    def outbound_policy(self, category: str) -> OutboundCategoryPolicy:
        if category not in self.outbound:
            raise DeploymentProfileError(f"unknown outbound category {category!r}")
        return self.outbound[category]

    def cross_border_allowed(self, host: str, category: str) -> bool:
        policy = self.outbound_policy(category)
        region = policy.host_region(host)
        if not region:
            return False
        return region.upper() != self.data_region.upper()


def _profiles_dir() -> Path:
    override = (os.environ.get("S3M_MEDX_DEPLOYMENT_PROFILES_DIR") or "").strip()
    return Path(override) if override else _PROFILE_ROOT


def _parse_crypto_suite(raw: str) -> MedxCryptoSuite:
    token = (raw or "").strip()
    try:
        return MedxCryptoSuite(token)
    except ValueError as exc:
        raise DeploymentProfileError(f"unknown minimum_crypto_suite: {token!r}") from exc


def _parse_outbound(doc: Dict[str, Any]) -> Dict[str, OutboundCategoryPolicy]:
    outbound_raw = doc.get("outbound") or {}
    if not isinstance(outbound_raw, dict):
        raise DeploymentProfileError("outbound must be a mapping")
    parsed: Dict[str, OutboundCategoryPolicy] = {}
    for category in _OUTBOUND_CATEGORIES:
        block = outbound_raw.get(category) or {}
        if not isinstance(block, dict):
            raise DeploymentProfileError(f"outbound.{category} must be a mapping")
        hosts = {
            str(h).strip().lower()
            for h in (block.get("allowed_hosts") or [])
            if str(h).strip()
        }
        regions_raw = block.get("host_regions") or {}
        if not isinstance(regions_raw, dict):
            raise DeploymentProfileError(f"outbound.{category}.host_regions must be a mapping")
        host_regions = {str(k).strip().lower(): str(v).strip().upper() for k, v in regions_raw.items()}
        for host in hosts:
            if host not in host_regions and hosts:
                raise DeploymentProfileError(
                    f"outbound.{category}: host {host!r} missing host_regions entry"
                )
        parsed[category] = OutboundCategoryPolicy(
            allowed_hosts=frozenset(hosts),
            host_regions=host_regions,
        )
    return parsed


def _validate_profile_consistency(profile: DeploymentProfile) -> None:
    region = profile.data_region.upper()
    if region not in _REGION_CODES:
        raise DeploymentProfileError(f"unsupported data_region: {profile.data_region!r}")

    if profile.fips_required and profile.minimum_crypto_suite == MedxCryptoSuite.CLASSICAL_V1:
        raise DeploymentProfileError(
            "fips_required profiles cannot use minimum_crypto_suite medx-classical-v1"
        )

    sovereign_ids = {"ksa_sovereign", "eu_sovereign", "onprem_airgapped"}
    if profile.profile_id in sovereign_ids:
        mp = profile.outbound_policy("model_providers")
        for host in mp.allowed_hosts:
            host_region = (mp.host_region(host) or "").upper()
            if host_region and host_region != region:
                raise DeploymentProfileError(
                    f"{profile.profile_id} cannot allow foreign model provider host {host!r} "
                    f"(region {host_region}, data_region {region})"
                )

    if profile.profile_id == "ksa_sovereign":
        for category in _OUTBOUND_CATEGORIES:
            pol = profile.outbound_policy(category)
            for host in pol.allowed_hosts:
                host_region = (pol.host_region(host) or "").upper()
                if host_region == "US":
                    raise DeploymentProfileError(
                        f"ksa_sovereign cannot allow US-hosted egress host {host!r} in {category}"
                    )

    if profile.profile_id == "eu_sovereign":
        mp = profile.outbound_policy("model_providers")
        for host in mp.allowed_hosts:
            host_region = (mp.host_region(host) or "").upper()
            if host_region == "US":
                raise DeploymentProfileError(
                    f"eu_sovereign cannot allow US-hosted model provider {host!r} without "
                    "dedicated EU endpoint configuration"
                )


def _build_profile(doc: Dict[str, Any], *, path: Path) -> DeploymentProfile:
    profile_id = str(doc.get("profile_id") or path.stem).strip()
    if not profile_id:
        raise DeploymentProfileError(f"missing profile_id in {path}")

    data_region = str(doc.get("data_region") or "").strip().upper()
    if not data_region:
        raise DeploymentProfileError(f"{profile_id}: data_region is required")

    identity = doc.get("allowed_identity_methods") or []
    if not isinstance(identity, list):
        raise DeploymentProfileError(f"{profile_id}: allowed_identity_methods must be a list")

    transfers = doc.get("approved_transfer_mechanisms") or []
    if not isinstance(transfers, list):
        raise DeploymentProfileError(f"{profile_id}: approved_transfer_mechanisms must be a list")

    profile = DeploymentProfile(
        profile_id=profile_id,
        display_name=str(doc.get("display_name") or profile_id),
        data_region=data_region,
        fips_required=bool(doc.get("fips_required")),
        minimum_crypto_suite=_parse_crypto_suite(str(doc.get("minimum_crypto_suite") or "")),
        key_backend=str(doc.get("key_backend") or "software_vault"),
        allowed_identity_methods=frozenset(str(m).strip() for m in identity if str(m).strip()),
        log_sinks=tuple(str(s).strip() for s in (doc.get("log_sinks") or []) if str(s).strip()),
        backup_targets=tuple(
            str(t).strip() for t in (doc.get("backup_targets") or []) if str(t).strip()
        ),
        inference_allowed=bool(doc.get("inference_allowed")),
        outbound=_parse_outbound(doc),
        approved_transfer_mechanisms=frozenset(str(t).strip() for t in transfers if str(t).strip()),
    )
    _validate_profile_consistency(profile)
    return profile


def load_deployment_profile(
    profile_id: Optional[str] = None,
    *,
    profiles_dir: Optional[Path] = None,
) -> DeploymentProfile:
    """Load one profile YAML; raises DeploymentProfileError when inconsistent."""
    token = (profile_id or os.environ.get(_ENV_PROFILE) or _DEFAULT_PROFILE_ID).strip()
    root = profiles_dir or _profiles_dir()
    path = root / f"{token}.yaml"
    if not path.is_file():
        raise DeploymentProfileError(f"deployment profile not found: {path}")
    with path.open(encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    if not isinstance(doc, dict):
        raise DeploymentProfileError(f"profile {path} must be a YAML mapping")
    return _build_profile(doc, path=path)


@lru_cache(maxsize=1)
def get_deployment_profile() -> DeploymentProfile:
    """Cached active profile for runtime egress and residency checks."""
    return load_deployment_profile()


def reset_deployment_profile_cache() -> None:
    get_deployment_profile.cache_clear()


def list_bundled_profile_ids(*, profiles_dir: Optional[Path] = None) -> list[str]:
    root = profiles_dir or _profiles_dir()
    if not root.is_dir():
        return []
    return sorted(p.stem for p in root.glob("*.yaml"))


@dataclass
class _ProfileLoadReport:
    loaded: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def validate_all_bundled_profiles(*, profiles_dir: Optional[Path] = None) -> _ProfileLoadReport:
    """Startup helper — every shipped profile must parse and be internally consistent."""
    report = _ProfileLoadReport()
    for profile_id in list_bundled_profile_ids(profiles_dir=profiles_dir):
        try:
            load_deployment_profile(profile_id, profiles_dir=profiles_dir)
            report.loaded.append(profile_id)
        except DeploymentProfileError as exc:
            report.errors.append(f"{profile_id}: {exc}")
    get_deployment_profile.cache_clear()
    return report
