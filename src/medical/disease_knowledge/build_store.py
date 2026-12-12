"""Build disease_knowledge SQLite from fixture slices or operator bulk drops."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Iterable, Set

from src.medical.disease_knowledge.store import DiseaseKnowledgeStore

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_SLICE = _REPO / "fixtures" / "medical" / "disease_knowledge" / "slice"


def _compute_information_content(phenotypes: Iterable[dict], disease_links: Iterable[dict]) -> dict[str, float]:
    """IC(term) = -log2(freq) where freq is fraction of diseases annotated with term."""
    disease_ids = {str(d["disease_id"]) for d in disease_links}
    n_dis = max(len(disease_ids), 1)
    counts: Counter[str] = Counter()
    for link in disease_links:
        counts[str(link["hpo_id"])] += 1
    ic: dict[str, float] = {}
    for p in phenotypes:
        hpo_id = str(p["hpo_id"])
        freq = counts.get(hpo_id, 0) / n_dis
        if freq <= 0:
            ic[hpo_id] = 0.0
        else:
            ic[hpo_id] = -math.log2(freq)
    max_ic = max(ic.values()) if ic else 1.0
    if max_ic <= 0:
        max_ic = 1.0
    return {k: v / max_ic for k, v in ic.items()}


def build_from_slice(
    *,
    slice_dir: Path | None = None,
    store: DiseaseKnowledgeStore | None = None,
) -> DiseaseKnowledgeStore:
    base = slice_dir or _DEFAULT_SLICE
    diseases = json.loads((base / "diseases.json").read_text(encoding="utf-8"))
    phenotypes = json.loads((base / "phenotypes.json").read_text(encoding="utf-8"))
    links = json.loads((base / "disease_phenotypes.json").read_text(encoding="utf-8"))
    symptom_map_path = base / "symptom_to_hpo.json"
    symptom_map = json.loads(symptom_map_path.read_text(encoding="utf-8")) if symptom_map_path.is_file() else {}

    ic_map = _compute_information_content(phenotypes, links)
    db = store or DiseaseKnowledgeStore()
    db.clear_all()

    for row in phenotypes:
        hpo_id = str(row["hpo_id"])
        db.insert_phenotype(
            hpo_id=hpo_id,
            label=str(row["label"]),
            parent_id=(str(row["parent_id"]) if row.get("parent_id") else None),
            ic=float(ic_map.get(hpo_id, 0.0)),
        )

    for row in diseases:
        db.insert_disease(
            disease_id=str(row["disease_id"]),
            label=str(row["label"]),
            pretest_rare=float(row.get("pretest_rare") or 1e-5),
            orpha_id=(str(row["orpha_id"]) if row.get("orpha_id") else None),
            icd11=(str(row["icd11"]) if row.get("icd11") else None),
            icd10=(str(row["icd10"]) if row.get("icd10") else None),
            genes=[str(g) for g in (row.get("genes") or [])],
        )

    for link in links:
        db.link_disease_phenotype(
            disease_id=str(link["disease_id"]),
            hpo_id=str(link["hpo_id"]),
            frequency=str(link.get("frequency") or ""),
        )

    for phrase, hpo_id in symptom_map.items():
        db.insert_symptom_map(str(phrase), str(hpo_id))

    return db


def ancestors(hpo_id: str, phenotype_rows: dict[str, dict]) -> Set[str]:
    out: Set[str] = set()
    current = hpo_id
    while current:
        out.add(current)
        parent = phenotype_rows.get(current, {}).get("parent_id")
        current = str(parent) if parent else ""
    return out
