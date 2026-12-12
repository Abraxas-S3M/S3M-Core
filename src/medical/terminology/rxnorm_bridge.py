"""RxNorm access via existing MEDX knowledge connector — no duplicate HTTP client."""

from __future__ import annotations

from typing import List, Optional

from src.medical.knowledge.service import KnowledgeService, get_knowledge_service
from src.medical.terminology.models import Concept, ConceptProvenance
from src.medical.terminology.systems import TerminologySystem


def knowledge_to_concept(record: dict) -> Concept:
    prov = ConceptProvenance(
        source_id=str(record.get("source_id") or "rxnorm"),
        record_id=str(record.get("record_id") or ""),
        url=str(record.get("url") or ""),
        retrieved_at=str(record.get("retrieved_at") or ""),
        source_version=str(record.get("source_version") or ""),
        licence=str(record.get("licence") or ""),
        content_sha256=str(record.get("content_sha256") or ""),
    )
    return Concept(
        system=TerminologySystem.RXNORM.value,
        code=prov.record_id,
        display=str(record.get("title") or prov.record_id),
        synonyms=[],
        source_version=prov.source_version,
        licence=prov.licence,
        provenance=prov,
    )


class RxNormBridge:
    def __init__(self, knowledge: Optional[KnowledgeService] = None) -> None:
        self._knowledge = knowledge or get_knowledge_service()

    def lookup(self, code: str) -> Optional[Concept]:
        out = self._knowledge.get_record("rxnorm", code, use_cache=True)
        if not out.get("found"):
            return None
        record = out.get("record") or {}
        return knowledge_to_concept(record)

    def search(self, text: str) -> List[Concept]:
        out = self._knowledge.search("rxnorm", text)
        return [knowledge_to_concept(row) for row in out.get("results") or []]
