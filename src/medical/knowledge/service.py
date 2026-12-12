"""Knowledge service — cache, rate limits, audit on retrieval."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import KnowledgePlatformConfig, load_knowledge_config
from src.medical.knowledge.connector import KnowledgeConnector, KnowledgeRecord
from src.medical.knowledge.licence_gate import assert_retrieval_permitted
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.ratelimit import RateLimiterRegistry
from src.medical.platform_hooks import append_audit


class KnowledgeService:
    def __init__(
        self,
        *,
        platform: Optional[KnowledgePlatformConfig] = None,
        cache: Optional[KnowledgeCache] = None,
        connectors: Optional[Dict[str, KnowledgeConnector]] = None,
        limiters: Optional[RateLimiterRegistry] = None,
    ) -> None:
        self._platform = platform or load_knowledge_config()
        self._limiters = limiters or RateLimiterRegistry()
        self._cache = cache or KnowledgeCache()
        self._connectors = connectors or build_connectors(
            platform=self._platform,
            limiters=self._limiters,
        )

    def list_sources(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for sid, scfg in sorted(self._platform.sources.items()):
            out.append(
                {
                    "source_id": sid,
                    "display_name": scfg.display_name,
                    "tier": scfg.tier,
                    "licence": scfg.licence,
                    "licence_ref": scfg.licence_ref,
                    "licence_cleared": scfg.licence_cleared,
                    "commercial_use": scfg.commercial_use,
                    "attribution": scfg.attribution,
                    "record_id_kind": scfg.record_id_kind,
                    "draft_notice": "DRAFT — clinician review required",
                }
            )
        return out

    def search(self, source: str, query: str, *, commercial: bool = True) -> Dict[str, Any]:
        connector = self._require_connector(source)
        scfg = self._platform.sources[source]
        assert_retrieval_permitted(scfg, commercial=commercial)
        append_audit("knowledge", "search", {"source": source, "query": query[:256]})
        self._limiters.wait(source)
        records = connector.fetch(query)
        for rec in records:
            self._cache.put(rec, ttl_seconds=scfg.cache_ttl_seconds)
        return {
            "source": source,
            "query": query,
            "licence": scfg.licence,
            "source_version": records[0].source_version if records else "none",
            "url": records[0].url if records else scfg.base_url,
            "results": [r.to_dict() for r in records],
            "draft_notice": "DRAFT — clinician review required",
        }

    def get_record(
        self, source: str, record_id: str, *, use_cache: bool = True, commercial: bool = True
    ) -> Dict[str, Any]:
        connector = self._require_connector(source)
        scfg = self._platform.sources[source]
        assert_retrieval_permitted(scfg, commercial=commercial)
        append_audit("knowledge", "get_record", {"source": source, "record_id": record_id})
        rec: Optional[KnowledgeRecord] = None
        if use_cache:
            rec = self._cache.get_latest_valid(source, record_id)
        if rec is None:
            self._limiters.wait(source)
            fetched = connector.fetch_record(record_id)
            if not fetched:
                return {
                    "source": source,
                    "record_id": record_id,
                    "found": False,
                    "licence": scfg.licence,
                    "draft_notice": "DRAFT — clinician review required",
                }
            for row in fetched:
                self._cache.put(row, ttl_seconds=scfg.cache_ttl_seconds)
            rec = fetched[0]
        return {
            "source": source,
            "record_id": record_id,
            "found": True,
            "licence": scfg.licence,
            "source_version": rec.source_version,
            "url": rec.url,
            "record": rec.to_dict(),
            "draft_notice": "DRAFT — clinician review required",
        }

    def health(self, source: Optional[str] = None) -> Dict[str, Any]:
        if source:
            connector = self._require_connector(source)
            return connector.health()
        return {
            "status": "ok",
            "sources": [self.health(s) for s in sorted(self._connectors)],
            "draft_notice": "DRAFT — clinician review required",
        }

    def _require_connector(self, source: str) -> KnowledgeConnector:
        if source not in self._connectors:
            raise KeyError(f"unknown knowledge source: {source}")
        return self._connectors[source]


_SERVICE: Optional[KnowledgeService] = None


def get_knowledge_service() -> KnowledgeService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = KnowledgeService()
    return _SERVICE


def reset_knowledge_service_for_tests() -> None:
    global _SERVICE
    _SERVICE = None
