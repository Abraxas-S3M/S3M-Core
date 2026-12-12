"""Search orchestration across the integrative knowledge store and licence gates."""

from __future__ import annotations

from typing import Dict, List, Optional

from src.medical.integrative.knowledge.config import IntegrativeKnowledgeConfig, load_integrative_knowledge_config
from src.medical.integrative.knowledge.linkouts import dhara_link_for_botanical
from src.medical.integrative.knowledge.loaders import load_all_fixture_slices, parse_ema_statuses
from src.medical.integrative.knowledge.models import EmaHerbalStatus, IntegrativeKnowledgeFact, SourceTier
from src.medical.integrative.knowledge.natural_medicines import NaturalMedicinesAdapter
from src.medical.integrative.knowledge.store import IntegrativeKnowledgeStore, get_integrative_knowledge_store


class IntegrativeKnowledgeService:
    def __init__(
        self,
        store: IntegrativeKnowledgeStore | None = None,
        cfg: IntegrativeKnowledgeConfig | None = None,
        natural_medicines: NaturalMedicinesAdapter | None = None,
    ) -> None:
        self._store = store or get_integrative_knowledge_store()
        self._cfg = cfg or load_integrative_knowledge_config()
        self._natural = natural_medicines or NaturalMedicinesAdapter(self._cfg)
        load_all_fixture_slices(self._store, self._cfg)

    @property
    def config(self) -> IntegrativeKnowledgeConfig:
        return self._cfg

    def search_facts(self, query: str, *, limit: int = 20) -> List[IntegrativeKnowledgeFact]:
        return self._store.search(query, limit=limit)

    def facts_by_source(self, query: str, source_id: str) -> List[IntegrativeKnowledgeFact]:
        if not self._cfg.is_operable(source_id):
            return []
        return self._store.search(query, source_id=source_id)

    def traditional_use_facts(self, query: str) -> List[IntegrativeKnowledgeFact]:
        return self._store.search(query, tier=SourceTier.T5.value)

    def mechanism_facts(self, query: str) -> List[IntegrativeKnowledgeFact]:
        return [
            f
            for f in self._store.search(query, tier=SourceTier.T4.value)
            if "mechanism_hint" in f.tags or "enzyme_activity" in f.tags
        ]

    def ema_status_for(self, botanical_name: str) -> Optional[EmaHerbalStatus]:
        key = botanical_name.lower()
        for status in parse_ema_statuses(self._cfg):
            if status.botanical_name.lower() in key or key in status.botanical_name.lower():
                return status
        hits = self.facts_by_source(botanical_name, "ema_hmpc")
        if not hits:
            return None
        row = hits[0]
        return EmaHerbalStatus(
            botanical_name=botanical_name,
            monograph_id=row.provenance.record_id,
            status=str(row.payload.get("status") or "traditional_use"),
            summary=row.body,
            url=row.provenance.url,
            provenance=row.provenance,
        )

    def tiers_present(self, query: str) -> List[str]:
        tiers = sorted({f.tier.value for f in self.search_facts(query, limit=50)})
        return tiers

    def source_summary(self, query: str) -> Dict[str, List[str]]:
        """Grouped record ids per operable source for aggregator wiring."""
        out: Dict[str, List[str]] = {}
        for sid in self._cfg.sources:
            if not self._cfg.is_operable(sid):
                continue
            facts = self.facts_by_source(query, sid)
            if facts:
                out[sid] = [f.provenance.record_id for f in facts]
        nm = self._natural.search(query)
        if nm:
            out["natural_medicines"] = [r["record_id"] for r in nm]
        link = dhara_link_for_botanical(query, self._cfg)
        if link:
            out["dhara"] = [link.record_id]
        return out


_SERVICE: Optional[IntegrativeKnowledgeService] = None


def get_integrative_knowledge_service() -> IntegrativeKnowledgeService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = IntegrativeKnowledgeService()
    return _SERVICE


def reset_integrative_knowledge_for_tests() -> None:
    global _SERVICE
    from src.medical.integrative.knowledge.store import reset_integrative_knowledge_store_for_tests

    _SERVICE = None
    reset_integrative_knowledge_store_for_tests()
