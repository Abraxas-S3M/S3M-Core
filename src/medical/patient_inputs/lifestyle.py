"""Lifestyle observations using Open mHealth / IEEE 1752.1 profile shapes (synthetic)."""

from __future__ import annotations

from typing import Any, Dict
from uuid import uuid4

from src.medical.patient_inputs.models import LifestyleObservationRequest

_ALLOWED_SCHEMAS = {
    "activity": {"omnh:PhysicalActivity", "omnh:StepCount"},
    "sleep": {"omnh:SleepDuration", "omnh:SleepEpisode"},
    "stress": {"omnh:StressLevel", "omnh:PerceivedStress"},
    "substances": {"omnh:SmokingStatus", "omnh:AlcoholConsumption"},
}


def build_lifestyle_entry(req: LifestyleObservationRequest) -> Dict[str, Any]:
    allowed = _ALLOWED_SCHEMAS.get(req.category, set())
    if req.schema_type not in allowed:
        raise ValueError(f"schema_type_not_allowed_for_category:{req.category}")

    entry_id = f"life-{uuid4().hex[:12]}"
    return {
        "entry_id": entry_id,
        "category": req.category,
        "schema_type": req.schema_type,
        "omh_profile": "open_mhealth_ieee_1752_1_synthetic",
        "payload": req.payload,
        "draft_notice": "DRAFT — clinician review required",
    }
