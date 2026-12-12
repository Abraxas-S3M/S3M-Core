"""Detect dose, duplicate, missing, and discontinued-but-taking discrepancies."""

from __future__ import annotations

from typing import Any, Dict, List
from uuid import uuid4

from src.medical.med_rec.recall_discrepancies import recall_discrepancies
from src.medical.med_rec.constants import (
    SOURCE_EHR_REQUEST,
    SOURCE_EHR_STATEMENT,
    SOURCE_PATIENT_SUPPLEMENT,
    SOURCE_PHARMACY_DISPENSE,
)

_DISCONTINUED = frozenset({"stopped", "completed", "cancelled", "entered-in-error", "on-hold"})
_ACTIVE_TAKING = frozenset({"active", "completed", "unknown"})


def detect_discrepancies(
    *,
    merged_proposals: List[Dict[str, Any]],
    raw_source_lines: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []

    for proposal in merged_proposals:
        doses = [d for d in (proposal.get("dose_texts") or []) if d]
        if len(set(doses)) > 1:
            findings.append(
                _finding(
                    "dose_mismatch",
                    proposal_id=proposal["proposal_id"],
                    message="Dose text differs across sources for the same therapy.",
                    details={"dose_texts": doses, "sources": proposal.get("sources")},
                )
            )

        contributing = list(proposal.get("contributing_lines") or [])
        patient_lines = [row for row in contributing if row.get("source") == SOURCE_PATIENT_SUPPLEMENT]
        pharmacy_lines = [row for row in contributing if row.get("source") == SOURCE_PHARMACY_DISPENSE]
        ehr_lines = [
            row
            for row in contributing
            if row.get("source") in {SOURCE_EHR_REQUEST, SOURCE_EHR_STATEMENT}
        ]
        still_taking_lines = patient_lines + pharmacy_lines
        if still_taking_lines and ehr_lines:
            ehr_stopped = any(str(row.get("status") or "").lower() in _DISCONTINUED for row in ehr_lines)
            still_active = any(
                str(row.get("status") or "active").lower() in _ACTIVE_TAKING for row in still_taking_lines
            )
            if ehr_stopped and still_active:
                findings.append(
                    _finding(
                        "discontinued_but_taking",
                        proposal_id=proposal["proposal_id"],
                        message="EHR marks therapy discontinued/stopped but pharmacy or patient report indicates ongoing use.",
                        details={
                            "ehr_statuses": [row.get("status") for row in ehr_lines],
                            "ongoing_sources": [row.get("line_id") for row in still_taking_lines],
                        },
                    )
                )

    ehr_rx = {
        str(row.get("rxcui") or row.get("normalized_display") or row.get("display_name") or "").lower()
        for row in raw_source_lines
        if row.get("source") in {SOURCE_EHR_REQUEST, SOURCE_EHR_STATEMENT} and not row.get("is_supplement")
    }
    merged_rx = {
        str(prop.get("rxcui") or prop.get("display_name") or "").lower()
        for prop in merged_proposals
        if not prop.get("is_supplement")
    }
    for token in sorted(ehr_rx - merged_rx):
        if not token:
            continue
        findings.append(
            _finding(
                "missing_from_reconciled_view",
                proposal_id=None,
                message="EHR medication not represented in merged proposal list (filtered or parse gap).",
                details={"therapy_key": token},
            )
        )

    pharmacy_only = [
        prop
        for prop in merged_proposals
        if SOURCE_PHARMACY_DISPENSE in (prop.get("sources") or [])
        and SOURCE_EHR_REQUEST not in (prop.get("sources") or [])
        and SOURCE_EHR_STATEMENT not in (prop.get("sources") or [])
    ]
    for prop in pharmacy_only:
        findings.append(
            _finding(
                "missing_ehr_order",
                proposal_id=prop["proposal_id"],
                message="Pharmacy dispense without matching EHR MedicationRequest/Statement.",
                details={"display_name": prop.get("display_name")},
            )
        )

    findings.extend(recall_discrepancies(merged_proposals=merged_proposals))
    return findings


def _finding(kind: str, *, proposal_id: str | None, message: str, details: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "discrepancy_id": f"disc-{uuid4().hex[:12]}",
        "kind": kind,
        "proposal_id": proposal_id,
        "message": message,
        "details": details,
    }
