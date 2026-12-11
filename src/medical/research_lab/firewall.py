"""Care firewall — molecular lab outputs must never bind to treatment or patient surfaces."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, model_validator


class ResearchLabFirewallError(ValueError):
    """Raised when a care-facing payload references research-lab artefacts."""


class CareSurface(str, Enum):
    """Care modules that must remain isolated from research_lab outputs."""

    PRECISION_ROUTE = "precision_route_input"
    CDS_CARD = "cds_card"
    PATIENT_VIEW = "patient_view"
    REPORT = "report"


_RESEARCH_REF_KEY = re.compile(
    r"^(research_lab_|molecular_hypothesis_|cellgemma_job_|scgpt_job_|boltz_job_).+",
    re.IGNORECASE,
)
OUTPUT_CLASSIFICATION = "research_molecular_hypothesis"

_FORBIDDEN_VALUE_MARKERS = frozenset(
    {
        OUTPUT_CLASSIFICATION,
        "medx.research_lab.v1",
        "research_lab_output_id",
    }
)


def _is_research_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in {
        "research_lab_output_id",
        "molecular_hypothesis_ref",
        "experiment_run_id",
        "research_lab_manifest_id",
    }:
        return True
    return bool(_RESEARCH_REF_KEY.match(key))


def scan_for_research_lab_leakage(value: Any, *, path: str = "$") -> list[str]:
    """Walk nested dict/list structures and report research-lab reference paths."""
    violations: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_str = str(key)
            child_path = f"{path}.{key_str}"
            if _is_research_key(key_str):
                violations.append(child_path)
            violations.extend(scan_for_research_lab_leakage(child, path=child_path))
        return violations
    if isinstance(value, (list, tuple)):
        for idx, child in enumerate(value):
            violations.extend(scan_for_research_lab_leakage(child, path=f"{path}[{idx}]"))
        return violations
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("rlab-") or text.startswith("mhl-"):
            violations.append(path)
        for marker in _FORBIDDEN_VALUE_MARKERS:
            if marker in text:
                violations.append(path)
    return violations


def assert_care_safe_payload(
    payload: Any,
    *,
    surface: CareSurface,
) -> None:
    """Fail closed before care workflows consume external or merged payloads."""
    hits = scan_for_research_lab_leakage(payload)
    if hits:
        raise ResearchLabFirewallError(
            f"{surface.value} cannot reference research_lab outputs: {', '.join(hits)}"
        )


class ResearchLabOutputRef(BaseModel):
    """
    Handle exported from research_lab only.

    Must never appear on care pydantic models — use ``CareSafeModel`` validators downstream.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    output_id: str
    experiment_id: str
    manifest_id: str
    classification: str = OUTPUT_CLASSIFICATION


class CareSafeModel(BaseModel):
    """Base for care-surface inputs — rejects embedded research-lab reference fields."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _reject_research_refs_in_payload(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            hits = scan_for_research_lab_leakage(dict(value))
            if hits:
                raise ValueError(f"research_lab reference forbidden: {', '.join(hits)}")
        return value


def validate_facts_source_refs(source_refs: Sequence[str]) -> None:
    """Report facts must not cite molecular hypothesis job outputs."""
    for ref in source_refs:
        assert_care_safe_payload({"source_ref": ref}, surface=CareSurface.REPORT)


def strip_research_keys_from_view(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Patient-facing views drop research keys rather than rendering them."""
    cleaned: dict[str, Any] = {}
    for key, value in payload.items():
        if _is_research_key(str(key)):
            continue
        if isinstance(value, Mapping):
            cleaned[key] = strip_research_keys_from_view(value)
        elif isinstance(value, list):
            cleaned[key] = [
                strip_research_keys_from_view(v) if isinstance(v, Mapping) else v for v in value
            ]
        else:
            cleaned[key] = value
    return cleaned
