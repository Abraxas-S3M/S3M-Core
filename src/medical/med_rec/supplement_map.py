"""Map patient supplement entries to ingredient rows for interaction screening."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.med_rec.constants import DRAFT_NOTICE, SOURCE_PATIENT_SUPPLEMENT
from src.medical.med_rec.knowledge_port import MedRecKnowledgePort, get_med_rec_knowledge_port


def _ingredients_from_body(body: Dict[str, Any], *, knowledge: MedRecKnowledgePort) -> List[Dict[str, Any]]:
    dsld = body.get("dsld")
    if isinstance(dsld, dict) and dsld.get("ingredients"):
        return [dict(x) for x in dsld["ingredients"] if isinstance(x, dict)]
    product_id = body.get("dsld_product_id")
    if product_id:
        from_knowledge = knowledge.supplement_ingredients(str(product_id))
        if from_knowledge:
            return from_knowledge
    botanical = body.get("botanical_mapping") or {}
    mapped = botanical.get("mapped_ingredients") or []
    if mapped:
        return [{"name": str(m.get("ingredient") or m), "amount": None} for m in mapped if isinstance(m, dict)]
    label = None
    if isinstance(dsld, dict):
        label = dsld.get("label")
    return [{"name": str(label or body.get("free_text_botanical") or "unspecified supplement"), "amount": None}]


def supplement_lines_to_med_rows(
    supplement_source_lines: List[Dict[str, Any]],
    *,
    knowledge: Optional[MedRecKnowledgePort] = None,
) -> List[Dict[str, Any]]:
    port = knowledge or get_med_rec_knowledge_port()
    rows: List[Dict[str, Any]] = []
    for src in supplement_source_lines:
        body = dict(src.get("body") or {})
        ingredients = _ingredients_from_body(body, knowledge=port)
        primary_name = str(ingredients[0].get("name") if ingredients else "supplement")
        rows.append(
            {
                "line_id": str(src.get("entry_id") or body.get("entry_id") or ""),
                "source": SOURCE_PATIENT_SUPPLEMENT,
                "status": "active",
                "display_name": primary_name,
                "dose_text": ingredients[0].get("amount") if ingredients else None,
                "ingredients": ingredients,
                "is_supplement": True,
                "patient_verified": bool(src.get("verified")),
                "draft_notice": DRAFT_NOTICE,
            }
        )
    return rows
