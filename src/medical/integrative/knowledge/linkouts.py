"""Link-out only sources — no ingestion (DHARA Ayurveda index)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote

from src.medical.integrative.knowledge.config import IntegrativeKnowledgeConfig


@dataclass(frozen=True)
class LinkOutReference:
    source_id: str
    record_id: str
    url: str
    licence: str
    attribution: str
    tier: str = "T3"


def dhara_link_for_botanical(
    botanical_name: str,
    cfg: IntegrativeKnowledgeConfig,
) -> Optional[LinkOutReference]:
    scfg = cfg.sources.get("dhara")
    if scfg is None or not scfg.enabled:
        return None
    term = botanical_name.strip()
    if not term:
        return None
    return LinkOutReference(
        source_id="dhara",
        record_id=f"dhara:search:{term.lower().replace(' ', '-')}",
        url=f"https://dharaonline.org/search?query={quote(term)}",
        licence=scfg.licence,
        attribution=scfg.attribution,
        tier="T3",
    )
