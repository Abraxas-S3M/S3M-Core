"""TerminologyService — lookup, search, translate across governed vocabularies."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Dict, List, Optional

from src.medical.knowledge.connector import KnowledgeRecord
from src.medical.platform_hooks import append_audit
from src.medical.terminology.cache import TerminologyCache
from src.medical.terminology.connectors.base import TerminologyKnowledgeConnector
from src.medical.terminology.crosswalk import translate_static
from src.medical.terminology.models import Concept, ConceptProvenance, SystemStaleness, TerminologyStatus, TranslateResult
from src.medical.terminology.offline import staleness_for_source
from src.medical.terminology.registry import build_terminology_connectors, source_id_for_system
from src.medical.terminology.rxnorm_bridge import RxNormBridge
from src.medical.terminology.source_config import load_terminology_source_fragments
from src.medical.terminology.systems import TerminologySystem, normalize_system, system_uri


def terminology_live_egress_enabled() -> bool:
    return os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") == "1"


def _record_to_concept(system: str, record: KnowledgeRecord) -> Concept:
    synonyms: List[str] = []
    payload = record.payload or {}
    for key in ("synonyms", "alt_labels", "synonym"):
        raw = payload.get(key)
        if isinstance(raw, list):
            synonyms.extend(str(x) for x in raw[:20])
    prov = ConceptProvenance(
        source_id=record.source_id,
        record_id=record.record_id,
        url=record.url,
        retrieved_at=record.retrieved_at,
        source_version=record.source_version,
        licence=record.licence,
        content_sha256=record.content_sha256,
    )
    return Concept(
        system=system,
        code=record.record_id,
        display=record.title,
        synonyms=synonyms,
        source_version=record.source_version,
        licence=record.licence,
        provenance=prov,
    )


class TerminologyService:
    def __init__(
        self,
        *,
        connectors: Optional[Dict[str, TerminologyKnowledgeConnector]] = None,
        cache: Optional[TerminologyCache] = None,
        rxnorm: Optional[RxNormBridge] = None,
    ) -> None:
        self._fragments = load_terminology_source_fragments()
        self._connectors = connectors if connectors is not None else build_terminology_connectors()
        self._cache = cache or TerminologyCache()
        self._rxnorm = rxnorm or RxNormBridge()

    def lookup(self, system: str, code: str) -> Optional[Concept]:
        uri = system_uri(normalize_system(system))
        append_audit("terminology", "lookup", {"system": uri, "code": code[:128]})
        version_stamp = self._version_stamp(uri)
        cached = self._cache.get(uri, code, version_stamp=version_stamp)
        if cached:
            return cached
        if uri == TerminologySystem.RXNORM.value:
            concept = self._rxnorm.lookup(code)
            if concept:
                self._cache.put(concept, version_stamp=version_stamp)
            return concept
        if uri == TerminologySystem.ICD10CM.value:
            concept = self._icd10cm_lookup(code)
            if concept:
                self._cache.put(concept, version_stamp=version_stamp)
            return concept
        connector = self._connector_for(uri)
        if connector is None:
            return None
        records = connector.lookup(code)
        if not records:
            return None
        concept = _record_to_concept(uri, records[0])
        self._cache.put(concept, version_stamp=version_stamp)
        return concept

    def search(self, system: str, text: str) -> List[Concept]:
        uri = system_uri(normalize_system(system))
        append_audit("terminology", "search", {"system": uri, "text": text[:256]})
        if uri == TerminologySystem.RXNORM.value:
            return self._rxnorm.search(text)
        if uri == TerminologySystem.ICD10CM.value:
            hit = self._icd10cm_lookup(text)
            return [hit] if hit else []
        connector = self._connector_for(uri)
        if connector is None:
            return []
        return [_record_to_concept(uri, row) for row in connector.search(text)]

    def translate(self, code: str, from_system: str, to_system: str) -> TranslateResult:
        from_uri = system_uri(normalize_system(from_system))
        to_uri = system_uri(normalize_system(to_system))
        append_audit(
            "terminology",
            "translate",
            {"from": from_uri, "to": to_uri, "code": code[:128]},
        )
        source = self.lookup(from_uri, code)
        if source is None:
            source = Concept(system=from_uri, code=code, display=code)
        rows, ambiguous = translate_static(code, from_uri, to_uri)
        targets: List[Concept] = []
        for row in rows:
            tgt_code = str(row.get("code") or "")
            display = str(row.get("display") or tgt_code)
            resolved = self.lookup(to_uri, tgt_code) or Concept(
                system=to_uri,
                code=tgt_code,
                display=display,
            )
            targets.append(resolved)
        if not targets and from_uri == TerminologySystem.ICD10CM.value and to_uri == TerminologySystem.ICD11.value:
            connector = self._connector_for(TerminologySystem.ICD11.value)
            if connector is not None:
                for row in connector.search(code):
                    targets.append(_record_to_concept(to_uri, row))
        return TranslateResult(source=source, targets=targets, ambiguous=ambiguous)

    def status(self) -> TerminologyStatus:
        live = terminology_live_egress_enabled()
        systems: List[SystemStaleness] = []
        for member in TerminologySystem:
            uri = member.value
            sid = source_id_for_system(uri) or ("rxnorm" if member == TerminologySystem.RXNORM else "")
            if member == TerminologySystem.RXNORM:
                stale = staleness_for_source("rxnorm", live_egress=live, connector_present=True)
            elif member == TerminologySystem.ICD10CM:
                stale = staleness_for_source("icd10cm", live_egress=False, connector_present=True)
            else:
                stale = staleness_for_source(
                    sid,
                    live_egress=live,
                    connector_present=sid in self._connectors,
                )
            systems.append(
                SystemStaleness(
                    system=uri,
                    source_id=sid or "crosswalk",
                    stale=bool(stale["stale"]),
                    reason=str(stale["reason"]),
                    pack_version=stale.get("pack_version"),
                    fixture_only=bool(stale["fixture_only"]),
                )
            )
        return TerminologyStatus(
            offline_mode=not live,
            live_egress_enabled=live,
            systems=systems,
        )

    def _connector_for(self, system_uri: str) -> Optional[TerminologyKnowledgeConnector]:
        sid = source_id_for_system(system_uri)
        return self._connectors.get(sid)

    def _version_stamp(self, system_uri: str) -> str:
        sid = source_id_for_system(system_uri)
        scfg = self._fragments.get(sid or "")
        if scfg:
            return f"{sid}:{scfg.cache_ttl_seconds}"
        return system_uri

    def _icd10cm_lookup(self, code: str) -> Optional[Concept]:
        normalized = code.strip().upper()
        rows, _ = translate_static(normalized, TerminologySystem.ICD10CM.value, TerminologySystem.ICD11.value)
        display = normalized
        if rows:
            display = str(rows[0].get("display") or normalized)
        return Concept(
            system=TerminologySystem.ICD10CM.value,
            code=normalized,
            display=display,
            source_version="icd10cm-crosswalk-fixture",
            licence="CMS ICD-10-CM — verify deployment licence",
        )


@lru_cache(maxsize=1)
def get_terminology_service() -> TerminologyService:
    return TerminologyService()
