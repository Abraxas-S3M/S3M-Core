"""Clinical evidence attachments for Patient 360 — research adapter citations, synthetic only."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping


def build_clinical_evidence(
    patient360: Mapping[str, Any], *, integration_snapshot: Mapping[str, Any]
) -> Dict[str, Any]:
    """Link structured chart data to research integration contracts without live API calls."""
    conditions = (patient360.get("medical_history") or {}).get("conditions") or []
    diabetes = any("diabetes" in str(c.get("display", "")).lower() for c in conditions)

    items: List[Dict[str, Any]] = []
    if diabetes:
        items.append(
            {
                "topic": "Type 2 diabetes mellitus (synthetic chart)",
                "evidence_class": "guideline_placeholder",
                "summary": "Synthetic record flags active T2D — retrieve society guidelines via approved connector.",
                "integration_refs": ["pyhealth", "atlas3"],
                "treatment_directive": False,
            }
        )

    civic = (integration_snapshot.get("integrations") or {}).get("civic_v2") or {}
    if civic:
        items.append(
            {
                "topic": "Somatic variant evidence (research)",
                "evidence_class": "molecular_research_stub",
                "summary": "CIViC adapter staged for variant-level citations; no patient-specific therapy implied.",
                "integration_refs": ["civic_v2", "cbioportal"],
                "treatment_directive": False,
            }
        )

    return {
        "human_review_required": True,
        "synthetic_only": True,
        "items": items,
        "citation_policy": "display_upstream_version_and_retrieval_timestamp_when_live",
    }