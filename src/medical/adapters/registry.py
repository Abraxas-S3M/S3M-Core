"""Concrete adapter registry populated from medx_sources.yaml."""

from __future__ import annotations

from typing import Dict, List

from src.medical.adapters.base import AdapterStatus, MedxUpstreamAdapter
from src.medical.config import list_source_repos
from src.medical.constants import PREFIX_SOURCES


class _YamlBackedAdapter(MedxUpstreamAdapter):
    def __init__(self, row: Dict[str, str]) -> None:
        self._row = row

    @property
    def name(self) -> str:
        return str(self._row.get("name") or "")

    def status(self) -> AdapterStatus:
        target = str(self._row.get("target") or "")
        if not target.startswith(PREFIX_SOURCES):
            target = f"{PREFIX_SOURCES}{self.name}/"
        commit = str(self._row.get("upstream_commit") or "").strip()
        return AdapterStatus(
            name=self.name,
            url=str(self._row.get("url") or ""),
            target_prefix=target,
            upstream_commit=commit,
            license_review=str(self._row.get("license_review") or "pending"),
            integrated=self.name in {
                "medplum",
                "ohif",
                "monai",
                "cbioportal",
                "civic_v2",
                "atlas3",
                "pyhealth",
                "scgpt",
                "boltz",
            },
            auto_execute=False,
        )


def get_adapter_registry() -> List[MedxUpstreamAdapter]:
    return [_YamlBackedAdapter(row) for row in list_source_repos()]


def adapter_status_map() -> Dict[str, Dict[str, object]]:
    return {a.name: a.status().to_dict() for a in get_adapter_registry()}