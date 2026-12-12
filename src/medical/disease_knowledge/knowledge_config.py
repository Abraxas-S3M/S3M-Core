"""Load knowledge source fragments for disease_knowledge (MX-47 extension point, local merge)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import yaml

_REPO = Path(__file__).resolve().parents[3]
_FRAGMENT_DIR = _REPO / "configs" / "medical" / "knowledge_sources.d"

CommercialUse = Literal["allowed", "requires_licence", "non_commercial", "unknown"]


@dataclass(frozen=True)
class DiseaseKnowledgeSourceConfig:
    source_id: str
    tier: str
    enabled: bool
    display_name: str
    allowed_hosts: frozenset[str]
    base_url: str
    licence: str
    commercial_use: CommercialUse
    attribution: Optional[str]
    licence_cleared: bool
    cache_ttl_seconds: int
    rate_limit_per_second: float
    record_id_kind: str


def _parse_commercial(raw: Any) -> CommercialUse:
    val = str(raw or "unknown").strip().lower()
    if val in ("allowed", "requires_licence", "non_commercial", "unknown"):
        return val  # type: ignore[return-value]
    return "unknown"


def load_source_fragments(fragment_dir: Path | None = None) -> Dict[str, DiseaseKnowledgeSourceConfig]:
    """Load YAML fragments; operator may add files without editing medx_knowledge_sources.yaml."""
    base = fragment_dir or _FRAGMENT_DIR
    if not base.is_dir():
        return {}
    out: Dict[str, DiseaseKnowledgeSourceConfig] = {}
    for path in sorted(base.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            continue
        sid = str(doc.get("source_id") or path.stem)
        raw = doc.get("source") if isinstance(doc.get("source"), dict) else doc
        if not isinstance(raw, dict):
            continue
        commercial = _parse_commercial(raw.get("commercial_use", doc.get("commercial_use")))
        licence_cleared = bool(raw.get("licence_cleared", doc.get("licence_cleared", False)))
        enabled = bool(raw.get("enabled", doc.get("enabled", True)))
        if commercial != "allowed" and not licence_cleared:
            enabled = False
        allowed = frozenset(str(h).strip().lower() for h in (raw.get("allowed_hosts") or []) if str(h).strip())
        out[sid] = DiseaseKnowledgeSourceConfig(
            source_id=sid,
            tier=str(raw.get("tier") or doc.get("tier") or "reference"),
            enabled=enabled,
            display_name=str(raw.get("display_name") or sid),
            allowed_hosts=allowed,
            base_url=str(raw.get("base_url") or "").rstrip("/") + "/",
            licence=str(raw.get("licence") or ""),
            commercial_use=commercial,
            attribution=(str(raw["attribution"]) if raw.get("attribution") else None),
            licence_cleared=licence_cleared,
            cache_ttl_seconds=int(raw.get("cache_ttl_seconds") or 86400),
            rate_limit_per_second=float(raw.get("rate_limit_per_second") or 1.0),
            record_id_kind=str(raw.get("record_id_kind") or "id"),
        )
    return out


def enabled_hosts(sources: Dict[str, DiseaseKnowledgeSourceConfig]) -> frozenset[str]:
    hosts: set[str] = set()
    for cfg in sources.values():
        if cfg.enabled:
            hosts |= set(cfg.allowed_hosts)
    return frozenset(hosts)


def assert_licence_policy(sources: Dict[str, DiseaseKnowledgeSourceConfig]) -> List[str]:
    """Return violation messages for CI licence gate."""
    violations: List[str] = []
    for sid, cfg in sources.items():
        if cfg.enabled and cfg.commercial_use != "allowed" and not cfg.licence_cleared:
            violations.append(f"{sid}: enabled without commercial_use=allowed or licence_cleared")
        if not cfg.licence.strip():
            violations.append(f"{sid}: missing licence text")
    return violations
