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
        if isinstance(doc.get("source"), dict):
            merged = dict(doc["source"])
            merged.setdefault("source_id", doc.get("source_id"))
            doc = {**doc, **merged}
        sid = str(doc.get("source_id") or path.stem)
        nested = doc.get("source")
        if isinstance(nested, dict):
            # Genomics connector fragments (MX-49) nest fields under `source:`.
            doc = {**nested, "source_id": sid}
        commercial = _parse_commercial(doc.get("commercial_use"))
        licence_cleared = bool(doc.get("licence_cleared", False))
        enabled = bool(doc.get("enabled", True))
        if commercial != "allowed" and not licence_cleared:
            enabled = False
        allowed = frozenset(str(h).strip().lower() for h in (doc.get("allowed_hosts") or []) if str(h).strip())
        out[sid] = DiseaseKnowledgeSourceConfig(
            source_id=sid,
            tier=str(doc.get("tier") or "reference"),
            enabled=enabled,
            display_name=str(doc.get("display_name") or sid),
            allowed_hosts=allowed,
            base_url=str(doc.get("base_url") or "").rstrip("/") + "/",
            licence=str(doc.get("licence") or ""),
            commercial_use=commercial,
            attribution=(str(doc["attribution"]) if doc.get("attribution") else None),
            licence_cleared=licence_cleared,
            cache_ttl_seconds=int(doc.get("cache_ttl_seconds") or 86400),
            rate_limit_per_second=float(doc.get("rate_limit_per_second") or 1.0),
            record_id_kind=str(doc.get("record_id_kind") or "id"),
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
