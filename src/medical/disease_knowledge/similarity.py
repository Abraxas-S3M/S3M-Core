"""Phenotype similarity (Resnik best-match average) for rare-disease ranking."""

from __future__ import annotations

from typing import Dict, Iterable, List, Set, Tuple

from src.medical.disease_knowledge.store import DiseaseKnowledgeStore


def _resnik_term_similarity(
    a: str,
    b: str,
    *,
    ic: Dict[str, float],
    parents: Dict[str, str | None],
) -> float:
    """Mission: information-content Resnik on shared ancestors (ontology is a tree slice)."""
    anc_a: Set[str] = {a}
    cur = a
    while cur:
        anc_a.add(cur)
        cur = parents.get(cur) or ""
    anc_b: Set[str] = {b}
    cur = b
    while cur:
        anc_b.add(cur)
        cur = parents.get(cur) or ""
    common = anc_a & anc_b
    if not common:
        return 0.0
    return max(ic.get(c, 0.0) for c in common)


def _best_match_average(patient_terms: Set[str], disease_terms: Set[str], store: DiseaseKnowledgeStore) -> float:
    parents: Dict[str, str | None] = {}
    ic: Dict[str, float] = {}
    for term in patient_terms | disease_terms:
        row = store.phenotype_row(term)
        if row:
            parents[term] = row.get("parent_id")
            ic[term] = float(row.get("ic") or 0.0)
    if not patient_terms or not disease_terms:
        return 0.0

    def _direction(src: Set[str], tgt: Set[str]) -> float:
        scores: List[float] = []
        for s in src:
            best = max(_resnik_term_similarity(s, t, ic=ic, parents=parents) for t in tgt)
            scores.append(best)
        return sum(scores) / len(scores)

    forward = _direction(patient_terms, disease_terms)
    backward = _direction(disease_terms, patient_terms)
    return (forward + backward) / 2.0


def rank_diseases_by_phenotypes(
    store: DiseaseKnowledgeStore,
    patient_hpo_ids: Iterable[str],
    *,
    limit: int = 10,
) -> List[Tuple[str, float, List[Tuple[str, str]]]]:
    """Return (disease_id, score, matched phenotype rows) sorted descending."""
    patient_set = {h for h in patient_hpo_ids if h}
    if not patient_set:
        return []
    ranked: List[Tuple[str, float, List[Tuple[str, str]]]] = []
    for row in store.list_diseases():
        disease_id = str(row["disease_id"])
        disease_terms = {h for h, _ in store.phenotypes_for_disease(disease_id)}
        score = _best_match_average(patient_set, disease_terms, store)
        matched = [(h, lbl) for h, lbl in store.phenotypes_for_disease(disease_id) if h in patient_set]
        ranked.append((disease_id, score, matched))
    ranked.sort(key=lambda x: (-x[1], x[0]))
    return [r for r in ranked if r[1] > 0][:limit]
