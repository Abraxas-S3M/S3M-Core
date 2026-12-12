from __future__ import annotations

from pathlib import Path

from src.medical.disease_knowledge.build_store import build_from_slice
from src.medical.disease_knowledge.store import DiseaseKnowledgeStore


def test_build_store_from_fixture_slice(tmp_path: Path) -> None:
    db = tmp_path / "dk.db"
    store = build_from_slice(store=DiseaseKnowledgeStore(db))
    assert store.disease_count() == 3
    assert store.phenotype_count() >= 8
    marfan = next(d for d in store.list_diseases() if d["disease_id"] == "MONDO:0007947")
    assert marfan["icd11"] == "LD27.1"
    phenos = store.phenotypes_for_disease("MONDO:0007947")
    assert any(h == "HP:0001166" for h, _ in phenos)
