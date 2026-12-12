from __future__ import annotations

from pathlib import Path

from src.medical.disease_knowledge.build_store import build_from_slice
from src.medical.disease_knowledge.similarity import rank_diseases_by_phenotypes
from src.medical.disease_knowledge.store import DiseaseKnowledgeStore


def test_marfan_ranks_first_on_arachnodactyly(tmp_path: Path) -> None:
    store = build_from_slice(store=DiseaseKnowledgeStore(tmp_path / "dk.db"))
    ranked = rank_diseases_by_phenotypes(store, ["HP:0001166", "HP:0001642"], limit=3)
    assert ranked
    assert ranked[0][0] == "MONDO:0007947"
    assert ranked[0][1] > 0
    assert len(ranked[0][2]) >= 2
