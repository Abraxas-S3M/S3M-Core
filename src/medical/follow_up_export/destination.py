"""Destination site export format and field allowlist — fails closed when misconfigured."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, FrozenSet, Mapping

import yaml

from src.medical.follow_up_export.constants import EXPORT_SCHEMA_VERSION
from src.medical.follow_up_export.errors import DestinationError


@dataclass(frozen=True)
class ExportDestination:
    destination_id: str
    display_name: str
    export_format: str
    allowed_fields: FrozenSet[str]
    excluded_content_categories: FrozenSet[str]
    receiver_contract_id: str
    max_body_bytes: int


def _config_path() -> Path:
    return Path(__file__).resolve().parents[3] / "configs" / "medical" / "medx_hospital_summary_export_v1.yaml"


@lru_cache(maxsize=1)
def load_export_policy() -> Dict[str, Any]:
    path = _config_path()
    if not path.is_file():
        raise DestinationError(f"export policy missing: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise DestinationError("export policy must be a mapping")
    return raw


def get_destination(destination_id: str) -> ExportDestination:
    policy = load_export_policy()
    destinations = policy.get("destinations")
    if not isinstance(destinations, dict):
        raise DestinationError("destinations block missing")
    entry = destinations.get(destination_id)
    if not isinstance(entry, dict):
        raise DestinationError(f"unknown destination {destination_id!r}")
    if not bool(entry.get("enabled", False)):
        raise DestinationError(f"destination {destination_id!r} disabled")
    allowed_raw = entry.get("allowed_fields") or []
    if not isinstance(allowed_raw, list) or not allowed_raw:
        raise DestinationError(f"destination {destination_id!r} missing allowed_fields")
    excluded_raw = entry.get("excluded_content_categories") or []
    sim = entry.get("simulated_receiver") or {}
    if not isinstance(sim, dict):
        sim = {}
    export_format = str(entry.get("export_format") or EXPORT_SCHEMA_VERSION)
    return ExportDestination(
        destination_id=destination_id,
        display_name=str(entry.get("display_name") or destination_id),
        export_format=export_format,
        allowed_fields=frozenset(str(f) for f in allowed_raw),
        excluded_content_categories=frozenset(str(c) for c in excluded_raw),
        receiver_contract_id=str(sim.get("contract_id") or ""),
        max_body_bytes=int(sim.get("max_body_bytes") or 65536),
    )


def apply_field_allowlist(document: Mapping[str, Any], destination: ExportDestination) -> Dict[str, Any]:
    """Keep only receiver-contract fields — surplus clinical data must not leak on the wire."""
    out: Dict[str, Any] = {}
    for key in destination.allowed_fields:
        if key in document:
            out[key] = document[key]
    if out.get("export_schema_version") != destination.export_format:
        out["export_schema_version"] = destination.export_format
    return out