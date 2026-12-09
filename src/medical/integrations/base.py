"""Integration interface base — Phase 2 staging contracts for acquired upstream repos."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional


@dataclass(frozen=True)
class IntegrationContract:
    integration_id: str
    display_name: str
    category: str
    upstream_name: str
    upstream_commit: str
    license_spdx: str
    status: str
    auto_execute: bool
    experimental: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "integration_id": self.integration_id,
            "display_name": self.display_name,
            "category": self.category,
            "upstream_name": self.upstream_name,
            "upstream_commit": self.upstream_commit,
            "license_spdx": self.license_spdx,
            "status": self.status,
            "auto_execute": self.auto_execute,
            "experimental": self.experimental,
        }


class MedxIntegrationInterface(ABC):
    @abstractmethod
    def contract(self) -> IntegrationContract:
        ...

    def synthetic_probe(self, *, patient_id: str) -> Dict[str, Any]:
        """Connectivity check using synthetic identifiers only — no network I/O."""
        c = self.contract()
        return {
            "integration_id": c.integration_id,
            "patient_id": patient_id,
            "reachable": False,
            "mode": "contract_only",
            "message": "Upstream not invoked — operator admission required.",
        }


class YamlAuditIntegration(MedxIntegrationInterface):
    def __init__(
        self,
        *,
        integration_id: str,
        display_name: str,
        category: str,
        source_row: Mapping[str, Any],
        audit_row: Mapping[str, Any],
        experimental: bool = False,
    ) -> None:
        self._integration_id = integration_id
        self._display_name = display_name
        self._category = category
        self._source_row = source_row
        self._audit_row = audit_row
        self._experimental = experimental

    def contract(self) -> IntegrationContract:
        return IntegrationContract(
            integration_id=self._integration_id,
            display_name=self._display_name,
            category=self._category,
            upstream_name=str(self._source_row.get("name") or ""),
            upstream_commit=str(self._source_row.get("upstream_commit") or ""),
            license_spdx=str(self._audit_row.get("license_spdx") or "UNKNOWN"),
            status="staged_contract",
            auto_execute=False,
            experimental=self._experimental,
        )