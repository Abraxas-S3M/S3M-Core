"""Merge patient-reported events into Patient Evidence Twin timelines (MX-09)."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.patient_inputs.constants import DRAFT_NOTICE, FEED_PATIENT_INPUTS
from src.medical.patient_inputs.models import PatientInputRecord


def patient_input_timeline_events(records: List[PatientInputRecord]) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for rec in records:
        label = _label_for_record(rec)
        events.append(
            {
                "occurred_at": rec.provenance.measured_at.isoformat(),
                "type": f"patient_input_{rec.input_type}",
                "label": label,
                "reference": rec.entry_id,
                "source_lineage": [
                    {
                        "feed_id": FEED_PATIENT_INPUTS,
                        "source_version": "patient_inputs_v1",
                        "identifier_namespace": rec.provenance.source.value,
                        "source_label": _source_label(rec),
                        "verified": rec.provenance.verified,
                    }
                ],
                "reconciliation_status": "patient_reported_unverified",
                "disagreements": [],
                "explanation": DRAFT_NOTICE,
                "patient_reported": True,
                "verified": rec.provenance.verified,
            }
        )
    return events


def augment_evidence_timeline(
    timeline: List[Dict[str, Any]],
    *,
    records: List[PatientInputRecord],
) -> List[Dict[str, Any]]:
    merged = list(timeline) + patient_input_timeline_events(records)
    merged.sort(key=lambda e: str(e.get("occurred_at") or ""), reverse=True)
    return merged


def _label_for_record(rec: PatientInputRecord) -> str:
    body = rec.body
    if rec.input_type == "meal":
        parts = [body.get("free_text") or body.get("barcode") or "Meal log"]
        res = body.get("barcode_resolution") or {}
        if res.get("description"):
            parts.append(str(res["description"]))
        return " — ".join(str(p) for p in parts if p)
    if rec.input_type == "supplement":
        dsld = body.get("dsld") or {}
        return str(dsld.get("label") or body.get("free_text_botanical") or "Supplement entry")
    if rec.input_type == "lifestyle":
        return f"{body.get('category')}: {body.get('schema_type')}"
    if rec.input_type == "pro":
        return f"PRO {body.get('instrument_key')} (score {body.get('total_score')})"
    return rec.input_type


def _source_label(rec: PatientInputRecord) -> str:
    detail = rec.provenance.source_detail or ""
    base = rec.provenance.source.value
    return f"{base}:{detail}" if detail else base
