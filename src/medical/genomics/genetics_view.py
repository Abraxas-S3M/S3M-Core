"""Side-by-side genetics review panel — lab, evidence release, change, and audit history."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.genomics.access import combined_genetics_access, verify_genetics_source_access
from src.medical.genomics.constants import DEMO_GENETICS_SOURCE
from src.medical.genomics.evidence_foundation.fixtures import fixture_catalog
from src.medical.genomics.evidence_foundation.mappings import registry_bytes_sha256
from src.medical.genomics import store as genomics_store
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.genomics.molecular_evidence import civic_evidence_for_gene_variant
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _allowed_patients(principal: MedxWorkflowPrincipal) -> List[str]:
    genomics_store.ensure_genomics_schema()
    conn = get_medx_workflow_connection()
    ids = [
        str(r["patient_id"])
        for r in conn.execute("SELECT DISTINCT patient_id FROM medx_genomics_lab_finding")
    ]
    return [pid for pid in ids if principal.allows_patient(pid)]


def genetics_queue_summary(*, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
    source_dec = verify_genetics_source_access(principal=principal, source_id=DEMO_GENETICS_SOURCE)
    genomics_store.ensure_genomics_schema()
    conn = get_medx_workflow_connection()
    allowed = _allowed_patients(principal) if source_dec.allowed else []
    counts = genomics_store.queue_counts(conn, allowed_patient_ids=allowed)
    if not source_dec.allowed:
        return {
            "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
            "access": source_dec.to_dict(),
            "open_genetics_reviews": None,
            "detail_redacted": True,
        }
    pending_mapping = conn.execute(
        "SELECT COUNT(*) AS c FROM medx_genomics_mapping_review WHERE status = 'pending_curator'"
    ).fetchone()
    return {
        "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
        "access": source_dec.to_dict(),
        "open_genetics_reviews": counts["open_genetics_reviews"],
        "pending_mapping_reviews": int(pending_mapping["c"]) if pending_mapping else 0,
        "fixture_catalog_sha256": fixture_catalog(),
        "verified_mappings_registry_sha256": registry_bytes_sha256(),
    }


def genetics_review_panel(
    *,
    principal: MedxWorkflowPrincipal,
    patient_id: str,
    review_item_id: Optional[str] = None,
) -> Dict[str, Any]:
    access = combined_genetics_access(
        principal=principal,
        patient_id=patient_id,
        source_id=DEMO_GENETICS_SOURCE,
    )
    if not access.allowed:
        raise HTTPException(status_code=403, detail=access.detail)

    genomics_store.ensure_genomics_schema()
    conn = get_medx_workflow_connection()

    lab_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM medx_genomics_lab_finding WHERE patient_id = ?",
            (patient_id,),
        )
    ]
    items = genomics_store.list_review_items_for_patient(conn, patient_id)
    if review_item_id:
        items = [i for i in items if i["review_item_id"] == review_item_id]
    if not items and review_item_id:
        raise HTTPException(status_code=404, detail="Genetics review item not found")

    active = items[-1] if items else None
    lab_report: Optional[Dict[str, Any]] = None
    prior_review: Optional[Dict[str, Any]] = None
    if active:
        rec_id = str(active["lab_report_record_id"])
        lab_report = conn.execute(
            "SELECT * FROM medx_record WHERE record_id = ?",
            (rec_id,),
        ).fetchone()
        lab_report = dict(lab_report) if lab_report else None
        if active.get("prior_review_id"):
            row = conn.execute(
                "SELECT * FROM medx_clinical_review WHERE review_id = ?",
                (active["prior_review_id"],),
            ).fetchone()
            prior_review = dict(row) if row else None

    evidence_release: Optional[Dict[str, Any]] = None
    change_detail: Optional[Dict[str, Any]] = None
    audit: List[Dict[str, Any]] = []
    if active:
        receipt = conn.execute(
            "SELECT * FROM medx_genomics_release_receipt WHERE receipt_id = ?",
            (active["receipt_id"],),
        ).fetchone()
        evidence_release = dict(receipt) if receipt else None
        change_detail = json.loads(active["payload_json"] or "{}")
        audit = genomics_store.list_audit_for_item(conn, str(active["review_item_id"]))

    civic_block: Optional[Dict[str, Any]] = None
    if lab_rows:
        first = lab_rows[0]
        try:
            civic_block = civic_evidence_for_gene_variant(
                gene_symbol=str(first.get("gene_symbol") or ""),
                variant_label=str(first.get("variant_key") or ""),
            )
        except Exception:
            civic_block = {
                "draft_notice": "DRAFT — clinician review required",
                "source_id": "civic",
                "evidence": [],
                "error": "civic_lookup_unavailable",
            }

    return {
        "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
        "inference_enabled": False,
        "patient_id": patient_id,
        "access": access.to_dict(),
        "lab_interpretations": lab_rows,
        "lab_report": lab_report,
        "evidence_release": evidence_release,
        "active_change": change_detail,
        "review_item": active,
        "historical_reviews": audit,
        "prior_clinical_review": prior_review,
        "civic_molecular_evidence": civic_block,
        "comparison_policy": {
            "policy_id": "genomics_reinterpretation_compare",
            "note": "Automated match defers diagnosis, treatment, and patient communication to reviewer.",
        },
    }


def genetics_review_item_before_update(
    *,
    principal: MedxWorkflowPrincipal,
    patient_id: str,
) -> Dict[str, Any]:
    """Return panel snapshot state as reviewer would have seen before curated reclassification landed."""
    access = combined_genetics_access(
        principal=principal,
        patient_id=patient_id,
        source_id=DEMO_GENETICS_SOURCE,
    )
    if not access.allowed:
        raise HTTPException(status_code=403, detail=access.detail)

    genomics_store.ensure_genomics_schema()
    conn = get_medx_workflow_connection()
    lab_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM medx_genomics_lab_finding WHERE patient_id = ?",
            (patient_id,),
        )
    ]
    baseline_receipt = conn.execute(
        """
        SELECT * FROM medx_genomics_release_receipt
        WHERE release_version = '2026.01.1' LIMIT 1
        """
    ).fetchone()
    return {
        "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
        "patient_id": patient_id,
        "lab_interpretations": lab_rows,
        "evidence_release": dict(baseline_receipt) if baseline_receipt else None,
        "active_change": None,
        "review_item": None,
        "note": "Baseline curated release v2026.01.1 aligned with lab likely_pathogenic calls; no open reinterpret item yet.",
    }
