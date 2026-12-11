"""Meal logging with USDA-first barcode resolution and OFF ephemeral lookup (MX-09)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.patient_inputs.knowledge_bridge import get_knowledge_connector
from src.medical.patient_inputs.models import MealLogRequest

_CULTURAL_PATH = Path("fixtures/medical/patient_inputs/cultural_foods.json")


def list_cultural_foods() -> List[Dict[str, Any]]:
    if not _CULTURAL_PATH.is_file():
        return []
    data = json.loads(_CULTURAL_PATH.read_text(encoding="utf-8"))
    return list(data.get("foods") or [])


def build_meal_entry(req: MealLogRequest) -> Dict[str, Any]:
    """Resolve barcode via MX-05 seam; never persist Open Food Facts payload bodies."""
    connector = get_knowledge_connector()
    barcode_resolution: Dict[str, Any] = {"strategy": "none"}
    off_ephemeral: Optional[Dict[str, Any]] = None

    if req.barcode:
        usda = connector.lookup_food_barcode(req.barcode)
        if usda is not None:
            barcode_resolution = {
                "strategy": "usda_fdc_first",
                "provider": usda.provider,
                "barcode": req.barcode,
                "description": usda.description,
                "nutrients": usda.nutrients,
            }
        else:
            off_ephemeral = connector.lookup_open_food_facts_live(req.barcode)
            barcode_resolution = {
                "strategy": "open_food_facts_live_only",
                "barcode": req.barcode,
                "persisted": False,
                "odbl_ephemeral": True,
            }

    cultural: Optional[Dict[str, Any]] = None
    if req.cultural_food_id:
        for food in list_cultural_foods():
            if food.get("id") == req.cultural_food_id:
                cultural = food
                break

    entry_id = f"meal-{uuid4().hex[:12]}"
    body: Dict[str, Any] = {
        "entry_id": entry_id,
        "free_text": req.free_text,
        "photo_reference": req.photo_reference,
        "barcode": req.barcode,
        "cultural_food": cultural,
        "barcode_resolution": barcode_resolution,
        "draft_notice": "DRAFT — clinician review required",
    }
    if off_ephemeral is not None:
        # Returned only in API response layer — stripped before SQLite insert.
        body["_off_ephemeral_lookup"] = off_ephemeral
    return body
