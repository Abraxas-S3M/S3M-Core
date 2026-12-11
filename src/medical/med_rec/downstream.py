"""Feeds for MX-16 interaction screening and MX-21 treatment route score (stubs)."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from src.medical.med_rec.constants import DRAFT_NOTICE
from src.medical.med_rec.models import CanonicalMedicationEntry


def interaction_screen_items(
    *,
    canonical: Sequence[CanonicalMedicationEntry],
    proposed: Sequence[Dict[str, Any]],
) -> List[str]:
    """Prefer clinician-approved list; otherwise label items as draft proposals."""
    items: List[str] = []
    if canonical:
        for entry in canonical:
            if entry.is_supplement:
                for ing in entry.ingredients:
                    name = str(ing.get("name") or "").strip()
                    if name:
                        items.append(name)
            else:
                name = entry.display_name.strip()
                if name:
                    items.append(name)
        return _dedupe(items)
    for prop in proposed:
        if prop.get("is_supplement"):
            for ing in prop.get("ingredients") or []:
                if isinstance(ing, dict):
                    name = str(ing.get("name") or "").strip()
                    if name:
                        items.append(name)
        else:
            name = str(prop.get("display_name") or "").strip()
            if name:
                items.append(name)
    return _dedupe(items)


def treatment_route_score_feed(
    *,
    patient_id: str,
    canonical: Sequence[CanonicalMedicationEntry],
    proposed: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    return {
        "patient_id": patient_id,
        "module": "med_rec",
        "consumer": "MX-21",
        "medication_count": len(canonical) if canonical else len(proposed),
        "items": interaction_screen_items(canonical=canonical, proposed=proposed),
        "requires_clinician_approval": not bool(canonical),
        "draft_notice": DRAFT_NOTICE,
    }


def _dedupe(items: List[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for it in items:
        key = it.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out
