"""Integrated MEDX checkpoint — ingest, tasks, producer handoff, and redacted briefs."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.admission import evaluate_model_admission
from src.medical.handoff.evidence_snapshot import issue_evidence_snapshot
from src.medical.handoff.producer_fixture import (
    build_deterministic_producer_contract,
    enrich_snapshot_anchors_from_bundle,
)
from src.medical.handoff.producer_validation import validate_producer_submission
from src.medical.handoff.specialist_producer import (
    SpecialistProducerContract,
    CandidateFinding,
    CitationEdge,
    SourceAnchor,
    ValidationResult,
    validate_producer_contract,
)
from src.medical.ingestion.pipeline import ingest_fhir_delivery, replay_historical_snapshot
from src.medical.persistence.store import MedxPersistenceStore, get_medx_store, _utc_now
from src.medical.redaction import public_inbox_counts, redact_finding_for_brief, redact_text_surface
from src.medical.workflow.access import load_scoped_follow_up_task, require_patient, require_source
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _store(db_path: Optional[str] = None) -> MedxPersistenceStore:
    return get_medx_store(db_path)


def ingest_fhir_for_principal(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    source_id: str,
    delivery_id: str,
    opaque_revision: str,
    bundle: Dict[str, Any],
    revision_seq: Optional[int] = None,
    learned_at: Optional[str] = None,
    reference_map_resolved: bool = True,
    source_accessible: bool = True,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    if not principal.allows_source(source_id):
        raise HTTPException(status_code=403, detail="Source grant denied for workflow principal")
    result = ingest_fhir_delivery(
        store,
        tenant_id=principal.tenant_id,
        source_id=source_id,
        delivery_id=delivery_id,
        opaque_revision=opaque_revision,
        bundle=bundle,
        revision_seq=revision_seq,
        learned_at=learned_at,
        reference_map_resolved=reference_map_resolved,
        source_accessible=source_accessible,
    )
    return result.to_dict()


def findings_brief(
    *, principal: MedxWorkflowPrincipal, store: MedxPersistenceStore, include_restricted: bool = False
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    raw = store.list_findings(tenant_id=principal.tenant_id, include_restricted=include_restricted)
    visible: List[Dict[str, Any]] = []
    for row in raw:
        if not principal.allows_patient(str(row.get("patient_id") or "")):
            continue
        redacted = redact_finding_for_brief(row)
        if redacted is not None:
            visible.append(redacted)
    pending = store.connection().execute(
        """
        SELECT COUNT(*) AS cnt FROM deliveries
        WHERE tenant_id = ? AND status LIKE 'pending%';
        """,
        (principal.tenant_id,),
    ).fetchone()
    pending_cnt = int(pending["cnt"]) if pending else 0
    counts = public_inbox_counts(
        open_tasks=store.logical_open_task_count(tenant_id=principal.tenant_id),
        pending_deliveries=pending_cnt,
    )
    return {
        "tenant_id": principal.tenant_id,
        "findings": visible,
        "inbox": counts,
        "human_review_required": True,
    }


def assign_task_owner(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    task_id: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.ASSIGNMENT):
        raise HTTPException(status_code=403, detail="MEDX assignment capability required")
    load_scoped_follow_up_task(store, principal=principal, task_id=task_id)
    now = _utc_now()
    with store.transaction() as conn:
        store.update_task_state(conn, task_id=task_id, state="open", owner_actor_id=principal.actor_id, now=now)
    return {"task_id": task_id, "owner_actor_id": principal.actor_id, "state": "open"}


def record_task_review(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    task_id: str,
    verdict: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    load_scoped_follow_up_task(store, principal=principal, task_id=task_id)
    with store.transaction() as conn:
        review_id = store.add_review(
            conn,
            task_id=task_id,
            actor_id=principal.actor_id,
            verdict=verdict,
            payload={"synthetic_only": True},
        )
    return {"review_id": review_id, "task_id": task_id, "verdict": verdict}


def close_task(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    task_id: str,
    closure_revision_key: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.ASSIGNMENT):
        raise HTTPException(status_code=403, detail="MEDX assignment capability required")
    load_scoped_follow_up_task(store, principal=principal, task_id=task_id)
    now = _utc_now()
    with store.transaction() as conn:
        store.update_task_state(
            conn,
            task_id=task_id,
            state="closed",
            closure_revision_key=closure_revision_key,
            now=now,
        )
    return {"task_id": task_id, "state": "closed", "closure_revision_key": closure_revision_key}


def reopen_task_after_invalidated_closure(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    task_id: str,
    reason: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    load_scoped_follow_up_task(store, principal=principal, task_id=task_id)
    now = _utc_now()
    with store.transaction() as conn:
        store.update_task_state(conn, task_id=task_id, state="reopened", closure_revision_key=None, now=now)
        store.add_review(
            conn,
            task_id=task_id,
            actor_id=principal.actor_id,
            verdict="reopen",
            payload={"reason": redact_text_surface(reason), "closure_invalidated": True},
            recorded_at=now,
        )
    return {"task_id": task_id, "state": "reopened"}


def historical_replay(*, principal: MedxWorkflowPrincipal, store: MedxPersistenceStore) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    timeline = replay_historical_snapshot(store, tenant_id=principal.tenant_id)
    return {"tenant_id": principal.tenant_id, "timeline": timeline}


def issue_producer_evidence_snapshot(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    patient_id: str,
    bounded_task: str,
    purpose: str,
    committed_revision_key: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    try:
        issued = issue_evidence_snapshot(
            store,
            principal=principal,
            patient_id=patient_id,
            bounded_task=bounded_task,
            purpose=purpose,
            committed_revision_key=committed_revision_key,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return issued.to_public_dict()


def submit_producer_contract(
    *,
    principal: MedxWorkflowPrincipal,
    store: MedxPersistenceStore,
    contract_body: Dict[str, Any],
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    contract = _contract_from_dict(contract_body)
    if contract.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=403, detail="Tenant mismatch for producer contract")
    require_patient(principal, contract.patient_id)

    # Client validation_results are untrusted; recompute on server.
    contract.validation_results = []
    disposition = validate_producer_submission(store, principal=principal, contract=contract)
    validate_producer_contract(contract)
    model_id = contract.requested_model_id
    execution_blocked = bool(
        model_id and not evaluate_model_admission(model_id).inference_allowed
    )
    accepted_findings = 0
    status = "rejected"
    if disposition.accept and disposition.materialize_candidates:
        status = "accepted"
    elif disposition.accept and not disposition.materialize_candidates:
        status = "accepted_no_candidates"

    dedupe_key = None
    if contract.evidence_snapshot_id:
        from src.medical.handoff.producer_validation import producer_submission_dedupe_key

        dedupe_key = producer_submission_dedupe_key(contract)
        prior = store.find_producer_submission_by_dedupe(
            tenant_id=principal.tenant_id,
            snapshot_id=contract.evidence_snapshot_id,
            dedupe_key=dedupe_key,
        )
        if prior and not (disposition.accept and disposition.materialize_candidates):
            reasons = disposition.bounded_reasons() or ["duplicate_submission:existing"]
            return {
                "submission_id": prior,
                "status": "rejected",
                "validation_results": [r.to_dict() for r in disposition.validation_results],
                "rejection_reasons": reasons,
                "findings_materialized": 0,
                "model_execution_blocked": execution_blocked,
                "inference_allowed": not execution_blocked,
                "server_disposition": {
                    "accept": False,
                    "materialize_candidates": False,
                    "lifecycle_state": disposition.lifecycle_state,
                },
            }

    submission_id = store.save_producer_submission(
        tenant_id=principal.tenant_id,
        contract=contract.to_dict(),
        validated_at=_utc_now(),
        status=status,
        snapshot_id=contract.evidence_snapshot_id or None,
        dedupe_key=dedupe_key,
        rejection_reasons=disposition.bounded_reasons() if status == "rejected" else [],
    )

    snapshot_row = (
        store.get_producer_evidence_snapshot(
            tenant_id=principal.tenant_id, snapshot_id=contract.evidence_snapshot_id
        )
        if contract.evidence_snapshot_id
        else None
    )
    rev_key = str(snapshot_row["committed_revision_key"]) if snapshot_row else ""

    if disposition.accept and disposition.materialize_candidates and rev_key:
        with store.transaction() as conn:
            for finding in contract.candidate_findings:
                if finding.restricted:
                    continue
                store.upsert_finding(
                    conn,
                    tenant_id=principal.tenant_id,
                    patient_id=contract.patient_id,
                    source_revision_key=rev_key,
                    external_id=finding.external_id,
                    display_summary=finding.summary,
                    restricted=finding.restricted,
                    producer_id=contract.producer_id,
                    payload={
                        "producer_version": contract.producer_version,
                        "confidence": finding.confidence,
                        "claim_type": finding.claim_type,
                        "lifecycle_state": disposition.lifecycle_state,
                        "evidence_snapshot_id": contract.evidence_snapshot_id,
                        "producer_kind": contract.producer_kind,
                    },
                )
                accepted_findings += 1

    combined_results = disposition.validation_results + contract.validation_results
    return {
        "submission_id": submission_id,
        "status": status,
        "validation_results": [r.to_dict() for r in combined_results],
        "rejection_reasons": disposition.bounded_reasons() if status == "rejected" else [],
        "findings_materialized": accepted_findings,
        "model_execution_blocked": execution_blocked,
        "inference_allowed": not execution_blocked,
        "server_disposition": {
            "accept": disposition.accept,
            "materialize_candidates": disposition.materialize_candidates,
            "lifecycle_state": disposition.lifecycle_state,
        },
    }


def run_deterministic_producer_fixture(
    *, principal: MedxWorkflowPrincipal, store: MedxPersistenceStore, seed: int
) -> Dict[str, Any]:
    from src.medical.fhir.synthetic import generate_synthetic_bundle
    from src.medical.ingestion.pipeline import ingest_fhir_delivery

    synth = generate_synthetic_bundle(seed)
    bundle = synth.bundle
    ingested = ingest_fhir_delivery(
        store,
        tenant_id=principal.tenant_id,
        source_id="synthea",
        delivery_id=f"fixture-{seed}",
        opaque_revision=f"rev-fixture-{seed}",
        bundle=bundle,
        revision_seq=1,
    )
    if ingested.source_revision_key is None:
        raise HTTPException(status_code=400, detail="fixture ingest did not yield revision key")
    patient_id = synth.patient_id
    issued = issue_evidence_snapshot(
        store,
        principal=principal,
        patient_id=str(patient_id),
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        committed_revision_key=ingested.source_revision_key,
    )
    delivery = store.get_accepted_delivery_by_revision_key(
        tenant_id=principal.tenant_id, source_revision_key=ingested.source_revision_key
    )
    if delivery:
        issued = enrich_snapshot_anchors_from_bundle(issued, bundle=delivery["bundle"])
    contract = build_deterministic_producer_contract(
        tenant_id=principal.tenant_id, issued_snapshot=issued
    )
    submit_out = submit_producer_contract(
        principal=principal, store=store, contract_body=contract.to_dict()
    )
    submit_out["evidence_snapshot_id"] = issued.snapshot_id
    return submit_out


def _patient_from_bundle(bundle: Dict[str, Any]) -> str:
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "Patient" and res.get("id"):
            return str(res["id"])
    return "unknown"


def _contract_from_dict(body: Dict[str, Any]) -> SpecialistProducerContract:
    findings = [
        CandidateFinding(
            external_id=str(f.get("external_id") or ""),
            summary=str(f.get("summary") or ""),
            confidence=float(f.get("confidence") or 0.0),
            restricted=bool(f.get("restricted")),
            claim_type=str(f.get("claim_type") or ""),
        )
        for f in body.get("candidate_findings") or []
    ]
    edges = [
        CitationEdge(
            edge_type=e.get("edge_type") or "derived_from",
            from_finding_external_id=str(e.get("from_finding_external_id") or ""),
            to_anchor_path=str(e.get("to_anchor_path") or ""),
            to_anchor_id=str(e.get("to_anchor_id") or ""),
        )
        for e in body.get("citation_edges") or []
    ]
    anchors = [
        SourceAnchor(
            tenant_id=str(a.get("tenant_id") or ""),
            source_id=str(a.get("source_id") or ""),
            opaque_revision=str(a.get("opaque_revision") or ""),
            content_sha256=str(a.get("content_sha256") or ""),
            resource_type=str(a.get("resource_type") or ""),
            resource_id=str(a.get("resource_id") or ""),
            path=str(a.get("path") or ""),
        )
        for a in body.get("source_anchors") or []
    ]
    prior_results = [
        ValidationResult(check=str(v.get("check") or ""), passed=bool(v.get("passed")), detail=str(v.get("detail") or ""))
        for v in body.get("validation_results") or []
    ]
    return SpecialistProducerContract(
        contract_version=str(body.get("contract_version") or ""),
        bounded_task=str(body.get("bounded_task") or ""),
        purpose=str(body.get("purpose") or ""),
        tenant_id=str(body.get("tenant_id") or ""),
        patient_id=str(body.get("patient_id") or ""),
        evidence_snapshot_id=str(body.get("evidence_snapshot_id") or ""),
        authorized_evidence_snapshot=dict(body.get("authorized_evidence_snapshot") or {}),
        producer_id=str(body.get("producer_id") or ""),
        producer_version=str(body.get("producer_version") or ""),
        candidate_findings=findings,
        citation_edges=edges,
        source_anchors=anchors,
        assumptions=[str(x) for x in body.get("assumptions") or []],
        contradictions=[str(x) for x in body.get("contradictions") or []],
        abstention_reasons=[str(x) for x in body.get("abstention_reasons") or []],
        validation_results=prior_results,
        requested_model_id=body.get("requested_model_id"),
        producer_kind=body.get("producer_kind"),
        model_run_provenance=body.get("model_run_provenance"),
    )