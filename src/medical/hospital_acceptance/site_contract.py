"""Versioned hospital site contract load and conformance validation (synthetic rehearsal)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

_REQUIRED_TOP = (
    "contract_schema",
    "contract_version",
    "site_id",
    "tenant_id",
    "operational_status",
    "upstream_patient_identity",
    "authorized_internal_patient_id",
    "trusted_sources",
)


@dataclass(frozen=True)
class SiteContract:
    path: Path
    raw: Dict[str, Any]

    @property
    def site_id(self) -> str:
        return str(self.raw["site_id"])

    @property
    def tenant_id(self) -> str:
        return str(self.raw["tenant_id"])

    @property
    def contract_version(self) -> str:
        return str(self.raw["contract_version"])

    @property
    def upstream_patient_id(self) -> str:
        ident = self.raw.get("upstream_patient_identity") or {}
        return str(ident.get("upstream_patient_id") or "")

    @property
    def internal_patient_id(self) -> str:
        return str(self.raw["authorized_internal_patient_id"])

    def trusted_source_adapter_ids(self) -> Tuple[str, ...]:
        sources = self.raw.get("trusted_sources") or []
        return tuple(str(s.get("source_adapter_id") or "") for s in sources if isinstance(s, dict))


def load_site_contract(path: Path) -> SiteContract:
    if not path.is_file():
        raise FileNotFoundError(f"site contract missing: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"invalid contract document: {path}")
    return SiteContract(path=path, raw=data)


def verify_site_conformance(contract: SiteContract) -> Dict[str, Any]:
    """Fail-closed checks before binding patients or admitting connectors."""
    errors: List[str] = []
    for key in _REQUIRED_TOP:
        if key not in contract.raw:
            errors.append(f"missing:{key}")
    schema = str(contract.raw.get("contract_schema") or "")
    if schema != "medx.hospital_site_contract.v1":
        errors.append("invalid:contract_schema")
    status = str(contract.raw.get("operational_status") or "").lower()
    if status not in {"rehearsal", "production_candidate"}:
        errors.append("invalid:operational_status")
    upstream = contract.upstream_patient_id.strip()
    internal = contract.internal_patient_id.strip()
    if not upstream or not internal:
        errors.append("invalid:patient_identity")
    sources = contract.raw.get("trusted_sources") or []
    if not sources:
        errors.append("missing:trusted_sources")
    for src in sources:
        if not isinstance(src, dict):
            errors.append("invalid:trusted_source_row")
            continue
        for sk in ("source_adapter_id", "source_namespace", "declared_source_id"):
            if not str(src.get(sk) or "").strip():
                errors.append(f"missing:trusted_sources.{sk}")
    return {
        "site_id": contract.site_id,
        "contract_version": contract.contract_version,
        "conformant": len(errors) == 0,
        "errors": errors,
    }


def verify_cross_site_mpi_match(alpha: SiteContract, beta: SiteContract) -> Dict[str, Any]:
    """Both sites must bind the same upstream MPI id for this rehearsal."""
    match = alpha.upstream_patient_id == beta.upstream_patient_id
    return {
        "upstream_patient_id": alpha.upstream_patient_id,
        "sites_match": match,
        "alpha_site": alpha.site_id,
        "beta_site": beta.site_id,
    }