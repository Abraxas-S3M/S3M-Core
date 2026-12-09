"""Deterministic clinician-review AI insights — no model execution in Phase 1."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from src.medical.clinical_safety import evaluate_clinical_output


def build_clinician_insights(patient360: Mapping[str, Any]) -> Dict[str, Any]:
    """Template insights grounded in structured synthetic fields only."""
    labs = patient360.get("laboratory_results") or []
    hba1c = next((l for l in labs if str(l.get("code")) == "4548-4"), None)
    conditions = (patient360.get("medical_history") or {}).get("conditions") or []
    has_t2d = any("diabetes" in str(c.get("display", "")).lower() for c in conditions)

    bullets: List[str] = []
    if hba1c is not None:
        val = hba1c.get("value")
        bullets.append(
            f"Synthetic HbA1c {val}{hba1c.get('unit', '')} — trend review suggested; not a treatment directive."
        )
    if has_t2d:
        bullets.append(
            "Active Type 2 diabetes in synthetic record — consider guideline-aligned review with attending clinician."
        )
    rad = patient360.get("radiology_summary") or {}
    if rad.get("conclusion"):
        bullets.append("Radiology text available for clinician attestation; AI did not interpret pixels.")

    narrative = " ".join(bullets) if bullets else "No additional synthetic insights."
    safety = evaluate_clinical_output(narrative)

    return {
        "human_review_required": True,
        "review_status": "pending_clinician",
        "insights": bullets,
        "unanswered_questions": [
            "Has outpatient follow-up been scheduled?",
            "Are allergy reconciliation notes current?",
        ],
        "citations": [
            {
                "type": "synthetic_fixture",
                "reference": f"seed={patient360.get('seed')}",
                "guideline_version": "not_applicable_phase1",
            }
        ],
        "safety": safety.to_dict(),
        "model_provenance": {
            "engine": "deterministic_baseline_v1",
            "medgemma_enabled": False,
            "execution_performed": False,
        },
    }