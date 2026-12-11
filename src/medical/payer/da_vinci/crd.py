"""Da Vinci Coverage Requirements Discovery (CRD) — CDS Hooks cards, synthetic payer stub."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.payer.safeguard import _DRAFT_NOTICE

CRD_HOOK_ID = "order-select"
CRD_SERVICE_ID = "medx-payer-crd-synthetic"


def cds_hooks_discovery() -> Dict[str, Any]:
    """CDS Hooks service discovery document (hosted under payer until MX-23 `/cds-services` proxy)."""
    return {
        "services": [
            {
                "hook": CRD_HOOK_ID,
                "id": CRD_SERVICE_ID,
                "title": "MEDX synthetic coverage requirements (Da Vinci CRD rehearsal)",
                "description": (
                    "Returns documentation cards for prior-authorization evidence gathering. "
                    f"{_DRAFT_NOTICE}."
                ),
                "prefetch": {
                    "patient": "Patient/{{context.patientId}}",
                    "coverage": "Coverage?patient={{context.patientId}}",
                },
            }
        ]
    }


def coverage_requirements_cards(*, hook_context: Dict[str, Any]) -> Dict[str, Any]:
    """
    Respond to order-select with non-adjudicative documentation cards only.
    Cards describe evidence to collect — never approve or deny coverage.
    """
    draft_type = str(hook_context.get("draftOrders", [{}])[0].get("resourceType") or "ServiceRequest")
    cards: List[Dict[str, Any]] = [
        {
            "summary": "Prior authorization documentation checklist (synthetic)",
            "detail": (
                "Gather clinical indication, conservative therapy trial, and relevant labs/imaging. "
                f"{_DRAFT_NOTICE}."
            ),
            "indicator": "info",
            "source": {"label": "MEDX Payer Stub"},
            "suggestions": [],
        },
        {
            "summary": f"Service context: {draft_type}",
            "detail": (
                "Use Da Vinci DTR to auto-populate payer questionnaire answers from the Patient Evidence "
                "Twin with citation-backed observations. Exchange via PAS when ready."
            ),
            "indicator": "info",
            "source": {"label": "Da Vinci CRD rehearsal"},
        },
    ]
    return {"cards": cards}
