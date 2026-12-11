"""Medication and supplement reconciliation orchestration (MX-14)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import HTTPException

from src.medical.med_rec.discrepancies import detect_discrepancies
from src.medical.med_rec.downstream import interaction_screen_items, treatment_route_score_feed
from src.medical.med_rec.fhir_extract import extract_medication_lines, extract_pharmacy_dispense_lines
from src.medical.med_rec.merge import merge_source_lines
from src.medical.med_rec.models import (
    CanonicalMedicationEntry,
    IngestSourcesRequest,
    MedRecHealthResponse,
    ReconcileActionRequest,
    ReconciliationView,
)
from src.medical.med_rec.normalize import normalize_medication_lines
from src.medical.med_rec.patient_inputs_port import get_patient_supplement_port
from src.medical.med_rec.store import MedRecStore
from src.medical.med_rec.supplement_map import supplement_lines_to_med_rows
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MedRecService:
    def __init__(self, store: Optional[MedRecStore] = None) -> None:
        self._store = store or MedRecStore(_default_db_path())

    @require_consent(category="clinical", purpose="care_coordination")
    def health(self, *, principal: MedxWorkflowPrincipal, patient_ref: str = "synthetic") -> MedRecHealthResponse:
        append_audit("med_rec", "health_check", {"patient_ref": patient_ref})
        _ = t("med_rec.health.banner", locale="en")
        return MedRecHealthResponse()

    @require_consent(category="clinical", purpose="care_coordination")
    def ingest_sources(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        req: IngestSourcesRequest,
    ) -> ReconciliationView:
        if req.patient_id != patient_id:
            raise HTTPException(status_code=400, detail="patient_id_mismatch")
        if principal.tenant_id is None:
            raise HTTPException(status_code=400, detail="tenant_required")
        ehr_lines = extract_medication_lines(req.ehr_medications)
        pharmacy_lines = extract_pharmacy_dispense_lines(req.pharmacy_dispenses)
        supplement_rows: List[Dict[str, Any]] = []
        if req.include_patient_supplements:
            raw_supplements = get_patient_supplement_port().list_supplement_lines(
                tenant_id=principal.tenant_id,
                patient_id=req.patient_id,
            )
            supplement_rows = supplement_lines_to_med_rows(raw_supplements)
        all_lines = normalize_medication_lines(ehr_lines + pharmacy_lines) + supplement_rows
        body = {
            "ehr_medications": req.ehr_medications,
            "pharmacy_dispenses": req.pharmacy_dispenses,
            "normalized_lines": all_lines,
        }
        self._store.save_source_snapshot(
            tenant_id=principal.tenant_id,
            patient_id=req.patient_id,
            body=body,
            updated_at=_now_iso(),
        )
        append_audit(
            "med_rec",
            "sources_ingested",
            {
                "patient_id": req.patient_id,
                "line_count": len(all_lines),
                "supplement_count": len(supplement_rows),
            },
        )
        return self.build_view(principal=principal, patient_id=patient_id)

    def build_view(self, *, principal: MedxWorkflowPrincipal, patient_id: str) -> ReconciliationView:
        snapshot = self._store.get_source_snapshot(patient_id=patient_id)
        lines = list((snapshot or {}).get("normalized_lines") or [])
        merged, merge_events = merge_source_lines(lines)
        discrepancies = detect_discrepancies(merged_proposals=merged, raw_source_lines=lines)
        canonical = self._store.list_canonical(patient_id)
        items = interaction_screen_items(canonical=canonical, proposed=merged)
        feed = treatment_route_score_feed(patient_id=patient_id, canonical=canonical, proposed=merged)
        append_audit(
            "med_rec",
            "reconciliation_view",
            {
                "patient_id": patient_id,
                "proposal_count": len(merged),
                "discrepancy_count": len(discrepancies),
                "canonical_count": len(canonical),
            },
        )
        return ReconciliationView(
            patient_id=patient_id,
            proposed_medications=merged,
            discrepancies=discrepancies,
            merge_events=merge_events,
            canonical_medications=canonical,
            interaction_screen_items=items,
            treatment_route_score_feed=feed,
        )

    @require_consent(category="clinical", purpose="care_coordination")
    def reconcile(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        req: ReconcileActionRequest,
    ) -> ReconciliationView:
        if req.patient_id != patient_id:
            raise HTTPException(status_code=400, detail="patient_id_mismatch")
        if principal.tenant_id is None:
            raise HTTPException(status_code=400, detail="tenant_required")
        action_id = f"rec-act-{uuid4().hex[:12]}"
        view = self.build_view(principal=principal, patient_id=patient_id)
        if req.action == "accept_proposal":
            if not req.proposal_id:
                raise HTTPException(status_code=422, detail="proposal_id_required")
            proposal = next((p for p in view.proposed_medications if p.get("proposal_id") == req.proposal_id), None)
            if proposal is None:
                raise HTTPException(status_code=404, detail="proposal_not_found")
            entry = CanonicalMedicationEntry(
                entry_id=f"canon-{uuid4().hex[:12]}",
                patient_id=req.patient_id,
                display_name=str(proposal.get("display_name") or ""),
                rxcui=proposal.get("rxcui"),
                is_supplement=bool(proposal.get("is_supplement")),
                ingredients=list(proposal.get("ingredients") or []),
                dose_text=(proposal.get("dose_texts") or [None])[0] if proposal.get("dose_texts") else None,
                sources=list(proposal.get("sources") or []),
                proposal_id=req.proposal_id,
                clinician_approved_at=_now_iso(),
                clinician_display_name=req.clinician_display_name,
            )
            self._store.save_canonical(entry)
        elif req.action == "remove_canonical":
            if not req.canonical_entry_id:
                raise HTTPException(status_code=422, detail="canonical_entry_id_required")
            if not self._store.delete_canonical(req.canonical_entry_id):
                raise HTTPException(status_code=404, detail="canonical_entry_not_found")
        elif req.action == "resolve_discrepancy":
            if not req.discrepancy_id:
                raise HTTPException(status_code=422, detail="discrepancy_id_required")
            if not any(d.get("discrepancy_id") == req.discrepancy_id for d in view.discrepancies):
                raise HTTPException(status_code=404, detail="discrepancy_not_found")
        elif req.action == "refresh_sources":
            snapshot = self._store.get_source_snapshot(patient_id=req.patient_id)
            if snapshot is None:
                raise HTTPException(status_code=404, detail="no_source_snapshot")
            ingest = IngestSourcesRequest(
                patient_id=req.patient_id,
                ehr_medications=list(snapshot.get("ehr_medications") or []),
                pharmacy_dispenses=list(snapshot.get("pharmacy_dispenses") or []),
                include_patient_supplements=True,
            )
            return self.ingest_sources(principal=principal, patient_id=patient_id, req=ingest)
        else:
            raise HTTPException(status_code=422, detail="unsupported_action")

        self._store.append_action_log(
            action_id=action_id,
            patient_id=req.patient_id,
            body={
                "action": req.action,
                "proposal_id": req.proposal_id,
                "canonical_entry_id": req.canonical_entry_id,
                "discrepancy_id": req.discrepancy_id,
                "resolution_note": req.resolution_note,
                "clinician_display_name": req.clinician_display_name,
                "principal": principal.actor_id,
            },
            created_at=_now_iso(),
        )
        append_audit(
            "med_rec",
            "clinician_reconcile_action",
            {
                "patient_id": req.patient_id,
                "action": req.action,
                "action_id": action_id,
            },
        )
        return self.build_view(principal=principal, patient_id=patient_id)


def _default_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_MED_REC_DB") or "").strip()
    return override or "data/medical/med_rec/store.db"


@lru_cache(maxsize=1)
def get_med_rec_service() -> MedRecService:
    path = _default_db_path()
    store = MedRecStore(":memory:" if path == ":memory:" else path)
    return MedRecService(store=store)


def reset_med_rec_service_cache() -> None:
    if hasattr(get_med_rec_service, "cache_clear"):
        get_med_rec_service.cache_clear()
