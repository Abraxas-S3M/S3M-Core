"""Supplement capture — DSLD ingredient lists and Ayurvedic/botanical mapping stub (MX-09)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.patient_inputs.knowledge_bridge import get_knowledge_connector
from src.medical.patient_inputs.models import SupplementScanRequest

_BOTANICAL_MAP = {
    "ashwagandha": [{"ingredient": "Withania somnifera root", "confidence": 0.92}],
    "turmeric": [{"ingredient": "Curcuma longa rhizome", "confidence": 0.95}],
    "triphala": [
        {"ingredient": "Emblica officinalis fruit", "confidence": 0.7},
        {"ingredient": "Terminalia bellirica fruit", "confidence": 0.7},
        {"ingredient": "Terminalia chebula fruit", "confidence": 0.7},
    ],
}


def map_botanical_free_text(text: str) -> Dict[str, Any]:
    lowered = " ".join(text.lower().split())
    mapped: List[Dict[str, Any]] = []
    unmapped_tokens: List[str] = []
    for token in lowered.replace(",", " ").split():
        if token in _BOTANICAL_MAP:
            mapped.extend(_BOTANICAL_MAP[token])
        elif len(token) > 2:
            unmapped_tokens.append(token)
    state = "mapped" if mapped and not unmapped_tokens else "partial" if mapped else "unmapped"
    return {
        "state": state,
        "mapped_ingredients": mapped,
        "unmapped_tokens": unmapped_tokens,
        "feeds_mx14_mx16_mx19": True,
        "draft_notice": "DRAFT — clinician review required",
    }


def build_supplement_entry(req: SupplementScanRequest) -> Dict[str, Any]:
    connector = get_knowledge_connector()
    dsld_payload: Optional[Dict[str, Any]] = None
    if req.dsld_product_id:
        dsld_payload = connector.lookup_dsld_product(req.dsld_product_id)

    botanical_mapping: Optional[Dict[str, Any]] = None
    if req.free_text_botanical:
        botanical_mapping = map_botanical_free_text(req.free_text_botanical)

    entry_id = f"supp-{uuid4().hex[:12]}"
    return {
        "entry_id": entry_id,
        "barcode": req.barcode,
        "dsld_product_id": req.dsld_product_id,
        "dsld": dsld_payload,
        "free_text_botanical": req.free_text_botanical,
        "botanical_mapping": botanical_mapping,
        "draft_notice": "DRAFT — clinician review required",
    }
