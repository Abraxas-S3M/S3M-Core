"""Supplement / food enforcement recalls into integrative product-quality screening."""

from __future__ import annotations

from typing import List

from src.medical.knowledge.openfda_ports import food_enforcement_recalls


def openfda_supplement_recall_flags(product_name: str) -> List[str]:
    """Map openFDA food enforcement rows to adulteration flags for quality screening."""
    flags: List[str] = []
    for row in food_enforcement_recalls(product_name):
        recall_no = str(row.get("recall_number") or "openfda-food-recall")
        flags.append(f"openfda_food_enforcement:{recall_no}")
    return flags
