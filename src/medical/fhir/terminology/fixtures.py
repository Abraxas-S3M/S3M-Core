"""Load versioned site terminology mapping releases from the synthetic registry fixture."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from src.medical.fhir.terminology.models import (
    MappingVerification,
    ReleaseReviewState,
    TerminologyMappingRelease,
    TerminologyMappingRule,
)

_DEFAULT_REGISTRY = (
    Path(__file__).resolve().parents[4] / "configs" / "medical" / "medx_site_terminology_mappings_v1.yaml"
)


def registry_bytes_sha256(path: Optional[Path] = None) -> str:
    p = path or _DEFAULT_REGISTRY
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _parse_verification(raw: Optional[dict]) -> MappingVerification:
    block = raw or {}
    return MappingVerification(
        verified_by=str(block.get("verified_by") or "unknown"),
        verified_at=str(block.get("verified_at") or ""),
        verification_method=str(block.get("verification_method") or "unspecified"),
    )


def _parse_rule(item: dict) -> TerminologyMappingRule:
    match = item.get("match") or {}
    canonical = item.get("canonical") or {}
    return TerminologyMappingRule(
        rule_id=str(item["rule_id"]),
        site_id=str(item["site_id"]),
        resource_type=str(item["resource_type"]),
        match_code_namespace=str(match.get("code_namespace") or ""),
        match_code=str(match.get("code") or ""),
        canonical_code_namespace=str(canonical.get("code_namespace") or ""),
        canonical_code=str(canonical.get("code") or ""),
        canonical_label=str(canonical.get("label") or ""),
        unit_rule=item.get("unit_rule") if isinstance(item.get("unit_rule"), dict) else None,
        method_rule=item.get("method_rule") if isinstance(item.get("method_rule"), dict) else None,
        verification=_parse_verification(item.get("verification")),
    )


@lru_cache(maxsize=4)
def load_mapping_registry(path_str: Optional[str] = None) -> Tuple[TerminologyMappingRelease, ...]:
    p = Path(path_str) if path_str else _DEFAULT_REGISTRY
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("terminology registry must be a mapping")
    contract_version = str(raw.get("contract_version") or "")
    digest = registry_bytes_sha256(p)
    site_adapters: Dict[str, str] = {}
    for site_id, site_block in (raw.get("sites") or {}).items():
        if isinstance(site_block, dict):
            site_adapters[str(site_id)] = str(site_block.get("source_adapter_id") or "")

    releases: List[TerminologyMappingRelease] = []
    for block in raw.get("releases") or []:
        if not isinstance(block, dict):
            continue
        state_raw = str(block.get("review_state") or "draft").lower()
        try:
            review_state = ReleaseReviewState(state_raw)
        except ValueError:
            review_state = ReleaseReviewState.DRAFT
        rules = tuple(_parse_rule(r) for r in (block.get("rules") or []) if isinstance(r, dict))
        releases.append(
            TerminologyMappingRelease(
                release_id=str(block["release_id"]),
                release_version=str(block.get("release_version") or ""),
                effective_date=str(block.get("effective_date") or ""),
                review_state=review_state,
                content_note=str(block.get("content_note") or ""),
                rules=rules,
                contract_version=contract_version,
                registry_digest_sha256=digest,
            )
        )
    return tuple(releases)


def release_by_id(release_id: str, path_str: Optional[str] = None) -> Optional[TerminologyMappingRelease]:
    for rel in load_mapping_registry(path_str):
        if rel.release_id == release_id:
            return rel
    return None


def site_id_for_adapter(adapter_id: str, path_str: Optional[str] = None) -> Optional[str]:
    p = Path(path_str) if path_str else _DEFAULT_REGISTRY
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    for site_id, site_block in (raw.get("sites") or {}).items():
        if isinstance(site_block, dict) and str(site_block.get("source_adapter_id")) == adapter_id:
            return str(site_id)
    return None


def adapter_for_site(site_id: str, path_str: Optional[str] = None) -> Optional[str]:
    p = Path(path_str) if path_str else _DEFAULT_REGISTRY
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    block = (raw.get("sites") or {}).get(site_id)
    if isinstance(block, dict):
        return str(block.get("source_adapter_id") or "") or None
    return None


def catalog_summary(path_str: Optional[str] = None) -> Dict[str, str]:
    """Stable digest catalog for acceptance documentation."""
    releases = load_mapping_registry(path_str)
    out: Dict[str, str] = {"registry_sha256": registry_bytes_sha256(Path(path_str) if path_str else None)}
    for rel in releases:
        payload = {
            "release_id": rel.release_id,
            "release_version": rel.release_version,
            "rules": [r.rule_id for r in rel.rules],
        }
        out[rel.release_id] = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    return out