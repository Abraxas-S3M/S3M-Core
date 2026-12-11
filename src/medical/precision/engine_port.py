"""Precision engine port — delegates to MX-21 when present; fixture fallback for UI rehearsal (MX-22)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from src.medical.precision.ui_models import (
    ClinicianPrecisionView,
    PatientExplanationLocale,
    PatientPrecisionView,
    TreatmentRouteRow,
)

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE = _REPO / "fixtures/medical/precision/synthetic_case_v1.json"
_DEFAULT_CASE = "syn-precision-001"


def _load_fixture(case_id: str) -> Dict[str, Any]:
    if not _FIXTURE.is_file():
        raise FileNotFoundError(f"precision UI fixture missing: {_FIXTURE}")
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if data.get("case_id") != case_id:
        raise KeyError(f"unknown synthetic precision case: {case_id}")
    return data


def clinician_view(case_id: str) -> ClinicianPrecisionView:
    """Clinician-facing precision bundle; fixture until UI is wired to score API responses."""
    payload = dict(_load_fixture(case_id))
    if "signature_summary" in payload and "signature" not in payload:
        payload["signature"] = payload.pop("signature_summary")
    return ClinicianPrecisionView.model_validate(payload)


def route_dimensions(case_id: str, route_id: str) -> TreatmentRouteRow:
    view = clinician_view(case_id)
    for row in view.routes:
        if row.route_id == route_id:
            return row
    raise KeyError(route_id)


def patient_explanation(case_id: str, locale: str) -> PatientExplanationLocale:
    payload = _load_fixture(case_id)
    block = payload.get("patient_explanation", {}).get(locale)
    if block is None:
        block = payload.get("patient_explanation", {}).get("en")
    if block is None:
        raise KeyError(f"locale not available: {locale}")
    return PatientExplanationLocale.model_validate(block)


def patient_view(case_id: str, locale: str, *, released: bool) -> PatientPrecisionView:
    return PatientPrecisionView(
        case_id=case_id,
        locale=locale,
        clinician_approved=released,
        explanation=patient_explanation(case_id, locale),
    )


def default_case_id() -> str:
    return _DEFAULT_CASE
