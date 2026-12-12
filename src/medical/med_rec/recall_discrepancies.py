"""Drug recall alerts into medication reconciliation discrepancies (openFDA enforcement)."""

from __future__ import annotations

from typing import Any, Dict, List
from uuid import uuid4

from src.medical.knowledge.openfda_ports import drug_enforcement_recalls


def recall_discrepancies(*, merged_proposals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    for proposal in merged_proposals:
        if proposal.get("is_supplement"):
            continue
        name = str(proposal.get("display_name") or "").strip()
        if not name:
            continue
        recalls = drug_enforcement_recalls(name)
        for recall in recalls:
            findings.append(
                {
                    "discrepancy_id": f"disc-{uuid4().hex[:12]}",
                    "kind": "openfda_drug_recall",
                    "proposal_id": proposal.get("proposal_id"),
                    "message": (
                        "DRAFT — clinician review required: openFDA reports an active drug recall "
                        "matching this therapy."
                    ),
                    "details": {
                        "recall_number": recall.get("recall_number"),
                        "product_description": recall.get("product_description"),
                        "reason_for_recall": recall.get("reason_for_recall"),
                        "openfda_endpoint": "drug/enforcement",
                    },
                }
            )
    return findings
