"""Load integrative knowledge source metadata and licence gates."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import yaml

_REPO = Path(__file__).resolve().parents[4]
_DEFAULT_PATH = _REPO / "configs" / "medical" / "integrative_knowledge_sources.yaml"


@dataclass(frozen=True)
class IntegrativeSourceConfig:
    source_id: str
    display_name: str
    licence: str
    commercial_use: str
    attribution: str
    enabled: bool
    licence_cleared: bool
    tier: str
    tier_chemistry: str
    tier_ethnobotany: str
    tier_traditional: str
    bulk_only: bool
    link_out_only: bool
    allowed_hosts: tuple[str, ...]
    api_key_env: str


def _parse_source(source_id: str, raw: Mapping[str, Any]) -> IntegrativeSourceConfig:
    return IntegrativeSourceConfig(
        source_id=source_id,
        display_name=str(raw.get("display_name") or source_id),
        licence=str(raw.get("licence") or "unknown"),
        commercial_use=str(raw.get("commercial_use") or "unknown"),
        attribution=str(raw.get("attribution") or ""),
        enabled=bool(raw.get("enabled", True)),
        licence_cleared=bool(raw.get("licence_cleared", False)),
        tier=str(raw.get("tier") or ""),
        tier_chemistry=str(raw.get("tier_chemistry") or raw.get("tier") or ""),
        tier_ethnobotany=str(raw.get("tier_ethnobotany") or ""),
        tier_traditional=str(raw.get("tier_traditional") or ""),
        bulk_only=bool(raw.get("bulk_only", False)),
        link_out_only=bool(raw.get("link_out_only", False)),
        allowed_hosts=tuple(raw.get("allowed_hosts") or ()),
        api_key_env=str(raw.get("api_key_env") or ""),
    )


@dataclass(frozen=True)
class IntegrativeKnowledgeConfig:
    sources: Dict[str, IntegrativeSourceConfig]

    def is_operable(self, source_id: str) -> bool:
        scfg = self.sources.get(source_id)
        if scfg is None:
            return False
        if not scfg.enabled:
            return False
        if scfg.commercial_use == "requires_licence" and not scfg.licence_cleared:
            return False
        return True


def load_integrative_knowledge_config(
    path: Optional[Path] = None,
) -> IntegrativeKnowledgeConfig:
    cfg_path = path or _DEFAULT_PATH
    doc = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    sources_raw = doc.get("sources") or {}
    sources = {sid: _parse_source(sid, raw) for sid, raw in sources_raw.items()}
    return IntegrativeKnowledgeConfig(sources=sources)
