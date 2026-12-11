"""Da Vinci Documentation Templates & Rules (DTR) — QuestionnaireResponse from Evidence Twin."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from src.medical.payer.dtr_citations import dtr_citations_subset_valid
from src.medical.payer.evidence_port import EvidenceTwinReader
from src.medical.payer.safeguard import _DRAFT_NOTICE, reject_adverse_coverage_text

SYNTHETIC_QUESTIONNAIRE_URL = (
    "http://hl7.org/fhir/uv/davinci-dtr/Questionnaire/pa-medx-synthetic"
)


def build_questionnaire_response(
    reader: EvidenceTwinReader,
    *,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
    service_code: str = "synthetic-pa-service",
) -> Dict[str, Any]:
    """Populate a FHIR QuestionnaireResponse with PET-backed answers and citation refs."""
    rows = reader.evidence_rows_for_dtr(
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feed_ids=granted_feed_ids,
    )
    allowed_refs = {ref for row in rows for ref in row.get("citation_refs", [])}
    items: List[Dict[str, Any]] = []

    items.append(_item_clinical_summary(rows, allowed_refs))
    items.append(
        {
            "linkId": "service-requested",
            "text": "Requested service (synthetic coding)",
            "answer": [{"valueString": service_code}],
        }
    )
    items.append(
        {
            "linkId": "draft-notice",
            "text": "Attestation",
            "answer": [{"valueString": _DRAFT_NOTICE}],
        }
    )

    response_text = " ".join(
        ans.get("answer", [{}])[0].get("valueString", "")
        for ans in items
        if ans.get("linkId") == "clinical-evidence-summary"
    )
    reject_adverse_coverage_text(response_text)
    if allowed_refs and not dtr_citations_subset_valid(response_text, allowed_refs):
        raise ValueError("DTR clinical summary must cite only Evidence Twin scoped refs")

    return {
        "resourceType": "QuestionnaireResponse",
        "status": "in-progress",
        "questionnaire": SYNTHETIC_QUESTIONNAIRE_URL,
        "subject": {"reference": f"Patient/{internal_patient_id}"},
        "item": items,
        "extension": [
            {
                "url": "https://medx.abraxas.local/fhir/StructureDefinition/dtr-citation-refs",
                "valueString": ",".join(sorted(allowed_refs)),
            }
        ],
    }


def _item_clinical_summary(rows: List[Dict[str, Any]], allowed_refs: Set[str]) -> Dict[str, Any]:
    if not rows:
        summary = f"No reconciled Evidence Twin rows available. {_DRAFT_NOTICE}."
        return {
            "linkId": "clinical-evidence-summary",
            "text": "Clinical evidence summary",
            "answer": [{"valueString": summary}],
        }
    parts: List[str] = []
    for row in rows:
        label = row.get("label") or "Observation"
        status = row.get("reconciliation_status") or "unknown"
        refs = row.get("citation_refs") or []
        ref_token = refs[0] if refs else "PET:unknown"
        parts.append(f"{label} (reconciliation={status}) per {ref_token}.")
    summary = " ".join(parts) + f" {_DRAFT_NOTICE}."
    reject_adverse_coverage_text(summary)
    return {
        "linkId": "clinical-evidence-summary",
        "text": "Clinical evidence summary",
        "answer": [{"valueString": summary}],
    }
