"""Disease knowledge orchestration — store build, HPO mapping, phenotype ranking."""

from __future__ import annotations

from functools import lru_cache
from typing import List

from src.medical.disease_knowledge.build_store import build_from_slice
from src.medical.disease_knowledge.hpo_mapping import map_findings_to_hpo
from src.medical.disease_knowledge.models import (
    DiseaseKnowledgeHealthResponse,
    PhenotypeRankRequest,
    RareDiseaseConsideration,
)
from src.medical.disease_knowledge.rare_candidates import rare_disease_considerations
from src.medical.disease_knowledge.store import DiseaseKnowledgeStore
from src.medical.platform_hooks import append_audit, require_consent, t


class DiseaseKnowledgeService:
    def __init__(self, store: DiseaseKnowledgeStore | None = None) -> None:
        self._store = store

    def _ensure_store(self) -> DiseaseKnowledgeStore:
        if self._store is None:
            self._store = build_from_slice()
        elif self._store.disease_count() == 0:
            build_from_slice(store=self._store)
        return self._store

    @require_consent(category="clinical", purpose="care_coordination")
    def health(self, *, patient_ref: str = "synthetic") -> DiseaseKnowledgeHealthResponse:
        store = self._ensure_store()
        _ = t("disease_knowledge.health.banner", locale="en")
        append_audit("disease_knowledge", "health_check", {"patient_ref": patient_ref})
        return DiseaseKnowledgeHealthResponse(
            disease_count=store.disease_count(),
            phenotype_count=store.phenotype_count(),
            store_path=str(store.db_path),
        )

    @require_consent(category="clinical", purpose="care_coordination")
    def rank_rare_diseases(self, body: PhenotypeRankRequest) -> List[RareDiseaseConsideration]:
        store = self._ensure_store()
        hpo_ids = map_findings_to_hpo(
            explicit_hpo_ids=body.patient_hpo_ids,
            symptom_texts=body.symptom_texts,
            store=store,
        )
        ranked = rare_disease_considerations(store, hpo_ids, limit=body.limit)
        append_audit(
            "disease_knowledge",
            "rare_disease_rank",
            {"hpo_count": len(hpo_ids), "result_count": len(ranked)},
        )
        return ranked


@lru_cache(maxsize=1)
def get_disease_knowledge_service() -> DiseaseKnowledgeService:
    return DiseaseKnowledgeService()


def reset_disease_knowledge_service() -> None:
    get_disease_knowledge_service.cache_clear()
