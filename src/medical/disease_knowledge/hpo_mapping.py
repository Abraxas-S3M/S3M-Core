"""Map patient-reported symptoms and clinician strings to HPO via terminology port + local store."""

from __future__ import annotations

from typing import Iterable, List, Set

from src.medical.disease_knowledge.store import DiseaseKnowledgeStore
from src.medical.disease_knowledge.terminology_port import TerminologyPort, get_terminology_port


def map_findings_to_hpo(
    *,
    explicit_hpo_ids: Iterable[str],
    symptom_texts: Iterable[str],
    store: DiseaseKnowledgeStore,
    terminology: TerminologyPort | None = None,
) -> List[str]:
    port = terminology or get_terminology_port()
    found: Set[str] = {h for h in explicit_hpo_ids if h}
    for text in symptom_texts:
        mapped = port.map_text_to_hpo(text)
        if mapped:
            found.add(mapped)
            continue
        local = store.map_symptom_phrase(text)
        if local:
            found.add(local)
    return sorted(found)
