"""Versioned per-site FHIR integration contracts for MEDX staging connectors."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set

import yaml

_REPO = Path(__file__).resolve().parents[3]
_SITES_DIR = _REPO / "configs" / "medical" / "fhir_sites"

CONTRACT_SCHEMA = "s3m.medx.fhir_site.v1"


@dataclass(frozen=True)
class ResourceProfileSpec:
    resource_type: str
    profile_urls: List[str]
    interactions: List[str]
    requirement: str


@dataclass(frozen=True)
class SearchSpec:
    resource_type: str
    parameters: List[str]
    requirement: str


@dataclass(frozen=True)
class SiteIntegrationContract:
    site_id: str
    contract_version: str
    fhir_version: str
    source_id: str
    source_adapter_id: str
    resource_profiles: List[ResourceProfileSpec]
    supported_searches: List[SearchSpec]
    pagination_style: str
    pagination_cursor_param: str
    pagination_requirement: str
    revision_version_id_path: str
    revision_predecessor_field: str
    revision_requirement: str
    required_envelope_metadata: List[str]
    fixture_verification: Dict[str, Any]
    connector_operations: Dict[str, Any]

    def capability_ids_from_contract(self) -> Dict[str, str]:
        """Map canonical capability ids to requirement level (required|optional)."""
        levels: Dict[str, str] = {}
        levels["fhir.version"] = "required"
        levels["source.identity"] = "required"
        pag_req = self.pagination_requirement or "required"
        levels[f"pagination.{self.pagination_style}"] = pag_req
        for profile in self.resource_profiles:
            for interaction in profile.interactions:
                cap = f"interaction.{interaction}.{profile.resource_type}"
                levels[cap] = profile.requirement
            if profile.profile_urls:
                levels[f"profile.{profile.resource_type}"] = "optional"
        for search in self.supported_searches:
            param_key = ".".join(search.parameters) if search.parameters else "none"
            levels[f"search.{search.resource_type}.{param_key}"] = search.requirement
        if self.revision_requirement != "optional":
            levels["revision.meta.versionId"] = self.revision_requirement
        levels["metadata.envelope_required_fields"] = "required"
        return levels

    def operation_requires_verified(self, operation: str) -> List[str]:
        ops = self.connector_operations or {}
        block = ops.get(operation) or {}
        raw = block.get("requires_verified") or []
        return [str(x) for x in raw]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "site_id": self.site_id,
            "contract_version": self.contract_version,
            "fhir_version": self.fhir_version,
            "source_identity": {
                "source_id": self.source_id,
                "source_adapter_id": self.source_adapter_id,
            },
            "resource_profiles": [
                {
                    "resource_type": p.resource_type,
                    "profile_urls": list(p.profile_urls),
                    "interactions": list(p.interactions),
                    "requirement": p.requirement,
                }
                for p in self.resource_profiles
            ],
            "pagination": {
                "style": self.pagination_style,
                "cursor_param": self.pagination_cursor_param,
                "requirement": self.pagination_requirement,
            },
            "revision_semantics": {
                "version_id_path": self.revision_version_id_path,
                "predecessor_envelope_field": self.revision_predecessor_field,
                "requirement": self.revision_requirement,
            },
            "required_envelope_metadata": list(self.required_envelope_metadata),
            "fixture_verification": dict(self.fixture_verification),
            "connector_operations": dict(self.connector_operations),
        }


def _parse_profiles(raw: List[Any]) -> List[ResourceProfileSpec]:
    out: List[ResourceProfileSpec] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        out.append(
            ResourceProfileSpec(
                resource_type=str(item.get("resource_type") or ""),
                profile_urls=[str(u) for u in (item.get("profile_urls") or [])],
                interactions=[str(i) for i in (item.get("interactions") or ["read"])],
                requirement=str(item.get("requirement") or "required"),
            )
        )
    return out


def _parse_searches(raw: List[Any]) -> List[SearchSpec]:
    out: List[SearchSpec] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        out.append(
            SearchSpec(
                resource_type=str(item.get("resource_type") or ""),
                parameters=[str(p) for p in (item.get("parameters") or [])],
                requirement=str(item.get("requirement") or "optional"),
            )
        )
    return out


def load_site_integration_contract(path: str | Path) -> SiteIntegrationContract:
    p = Path(path)
    if not p.is_absolute():
        p = _REPO / p
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("site contract must be mapping")
    source = data.get("source_identity") or {}
    pagination = data.get("pagination") or {}
    revision = data.get("revision_semantics") or {}
    return SiteIntegrationContract(
        site_id=str(data.get("site_id") or ""),
        contract_version=str(data.get("contract_version") or ""),
        fhir_version=str(data.get("fhir_version") or ""),
        source_id=str(source.get("source_id") or ""),
        source_adapter_id=str(source.get("source_adapter_id") or ""),
        resource_profiles=_parse_profiles(data.get("resource_profiles") or []),
        supported_searches=_parse_searches(data.get("supported_searches") or []),
        pagination_style=str(pagination.get("style") or "cursor_opaque"),
        pagination_cursor_param=str(pagination.get("cursor_param") or "_cursor"),
        pagination_requirement=str(pagination.get("requirement") or "required"),
        revision_version_id_path=str(revision.get("version_id_path") or "meta.versionId"),
        revision_predecessor_field=str(revision.get("predecessor_envelope_field") or "predecessor"),
        revision_requirement=str(revision.get("requirement") or "required"),
        required_envelope_metadata=[str(f) for f in (data.get("required_envelope_metadata") or [])],
        fixture_verification=dict(data.get("fixture_verification") or {}),
        connector_operations=dict(data.get("connector_operations") or {}),
    )


def default_contract_path_for_site(site_id: str) -> Path:
    return _SITES_DIR / f"{site_id}.contract.yaml"


@lru_cache(maxsize=8)
def load_site_contract_by_id(site_id: str) -> SiteIntegrationContract:
    path = default_contract_path_for_site(site_id)
    if not path.is_file():
        raise FileNotFoundError(f"missing site contract: {path}")
    return load_site_integration_contract(path)


def clear_site_contract_cache() -> None:
    load_site_contract_by_id.cache_clear()  # type: ignore[attr-defined]


def resolve_contract_from_staging_config(cfg: Mapping[str, Any]) -> SiteIntegrationContract:
    pilot = cfg.get("pilot") or {}
    site_id = str(pilot.get("site_id") or "")
    explicit = str(cfg.get("site_integration_contract_path") or "").strip()
    if explicit:
        return load_site_integration_contract(explicit)
    if site_id:
        return load_site_contract_by_id(site_id)
    raise ValueError("staging config missing pilot.site_id and site_integration_contract_path")


def contract_resource_types(contract: SiteIntegrationContract) -> Set[str]:
    return {p.resource_type for p in contract.resource_profiles if p.resource_type}


def compare_contract_versions(
    previous: Optional[Mapping[str, Any]],
    current: SiteIntegrationContract,
    *,
    advertised_capability_ids: Set[str],
) -> List[str]:
    """Detect operator-visible drift between last verified conformance and new contract/server."""
    if not previous:
        return []
    changes: List[str] = []
    prev_version = str(previous.get("configured_contract_version") or "")
    if prev_version and prev_version != current.contract_version:
        changes.append(f"contract_version_changed:{prev_version}->{current.contract_version}")
    prev_caps = set(previous.get("verified_capability_ids") or [])
    for profile in current.resource_profiles:
        cap = f"interaction.read.{profile.resource_type}"
        if profile.requirement == "required" and cap in prev_caps and cap not in advertised_capability_ids:
            changes.append(f"declared_profile_disappeared:{profile.resource_type}")
    prev_pagination = str(previous.get("verified_pagination_style") or "")
    if prev_pagination and prev_pagination != current.pagination_style:
        changes.append(f"pagination_contract_changed:{prev_pagination}->{current.pagination_style}")
    if previous.get("fhir_version") and str(previous.get("fhir_version")) != current.fhir_version:
        changes.append("fhir_version_field_changed")
    return changes