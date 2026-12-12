"""Grounding configuration — source tiers and domain fan-out."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

import yaml

_DEFAULT = Path("configs/medical/medx_grounding.yaml")


@dataclass(frozen=True)
class GroundingConfig:
    source_tiers: Dict[str, int]
    min_evidence_tier: int
    max_items_per_source: int
    max_pack_size: int
    domain_sources: Dict[str, Tuple[str, ...]]
    pending_sources: Tuple[str, ...]
    prompt_template_id: str


def load_grounding_config(path: Optional[Path] = None) -> GroundingConfig:
    p = path or _DEFAULT
    doc = yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else {}
    if not isinstance(doc, dict):
        doc = {}
    tiers = {str(k): int(v) for k, v in (doc.get("source_tiers") or {}).items()}
    domains_raw = doc.get("domain_sources") or {}
    domains: Dict[str, Tuple[str, ...]] = {}
    for key, sources in domains_raw.items():
        if isinstance(sources, list):
            domains[str(key)] = tuple(str(s) for s in sources)
    pending = tuple(str(s) for s in (doc.get("pending_sources") or []))
    return GroundingConfig(
        source_tiers=tiers,
        min_evidence_tier=int(doc.get("min_evidence_tier", 4)),
        max_items_per_source=int(doc.get("max_items_per_source", 3)),
        max_pack_size=int(doc.get("max_pack_size", 24)),
        domain_sources=domains,
        pending_sources=pending,
        prompt_template_id=str(doc.get("prompt_template_id") or "medx.grounding.answer.v1"),
    )
