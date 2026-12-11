"""RxNorm normalization for cross-source medication matching (MX-05)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.med_rec.constants import DRAFT_NOTICE
from src.medical.med_rec.knowledge_port import MedRecKnowledgePort, get_med_rec_knowledge_port


def normalize_medication_line(
    line: Dict[str, Any],
    *,
    knowledge: Optional[MedRecKnowledgePort] = None,
) -> Dict[str, Any]:
    port = knowledge or get_med_rec_knowledge_port()
    enriched = dict(line)
    match = None
    rxcui = enriched.get("rxcui")
    if rxcui:
        match = port.normalize_rxcui(str(rxcui))
    if match is None:
        name = str(enriched.get("display_name") or "")
        match = port.normalize_drug_name(name)
    if match is not None:
        enriched["rxcui"] = match.rxcui
        enriched["normalized_display"] = match.display_name
        enriched["rxnorm_tty"] = match.tty
    else:
        enriched["normalized_display"] = str(enriched.get("display_name") or "").strip().lower()
        enriched["rxnorm_tty"] = None
    enriched["normalization_state"] = "rxnorm" if match else "display_fallback"
    enriched["draft_notice"] = DRAFT_NOTICE
    return enriched


def normalize_medication_lines(
    lines: List[Dict[str, Any]],
    *,
    knowledge: Optional[MedRecKnowledgePort] = None,
) -> List[Dict[str, Any]]:
    return [normalize_medication_line(row, knowledge=knowledge) for row in lines]
