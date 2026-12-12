"""Produce rare-disease considerations and optional low-pretest R4 candidates."""

from __future__ import annotations

import json
from typing import List

from src.medical.disease_knowledge.models import MatchedPhenotype, RareDiseaseConsideration
from src.medical.disease_knowledge.similarity import rank_diseases_by_phenotypes
from src.medical.disease_knowledge.store import DiseaseKnowledgeStore
from src.medical.precision.diagnostic_confidence import Candidate


def rare_disease_considerations(
    store: DiseaseKnowledgeStore,
    patient_hpo_ids: List[str],
    *,
    limit: int = 5,
) -> List[RareDiseaseConsideration]:
    rows = rank_diseases_by_phenotypes(store, patient_hpo_ids, limit=limit)
    out: List[RareDiseaseConsideration] = []
    for disease_id, score, matched in rows:
        meta = next((d for d in store.list_diseases() if str(d["disease_id"]) == disease_id), None)
        if not meta:
            continue
        genes = json.loads(str(meta.get("genes_json") or "[]"))
        pheno_models = [
            MatchedPhenotype(hpo_id=h, label=lbl, in_patient=True, in_disease_profile=True) for h, lbl in matched
        ]
        out.append(
            RareDiseaseConsideration(
                disease_id=disease_id,
                label=str(meta["label"]),
                similarity_score=round(score, 4),
                matched_phenotypes=pheno_models,
                orpha_id=(str(meta["orpha_id"]) if meta.get("orpha_id") else None),
                icd11_code=(str(meta["icd11"]) if meta.get("icd11") else None),
                icd10_code=(str(meta["icd10"]) if meta.get("icd10") else None),
                genes=[str(g) for g in genes],
                pretest_suggestion=float(meta.get("pretest_rare") or 1e-5),
            )
        )
    return out


def append_r4_candidates(
    base: List[Candidate],
    considerations: List[RareDiseaseConsideration],
    *,
    max_append: int = 3,
) -> List[Candidate]:
    """Add low-pretest candidates without LR rows — never alters existing LR values."""
    existing = {c.dx_id for c in base}
    out = list(base)
    for row in considerations[:max_append]:
        dx_id = f"rare:{row.disease_id}"
        if dx_id in existing:
            continue
        out.append(Candidate(dx_id=dx_id, pretest=min(max(row.pretest_suggestion, 1e-8), 1e-3), lr={}))
        existing.add(dx_id)
    return out
