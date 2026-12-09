"""Idempotent handoff consumers — each store owns its rows; intake FHIR remains authoritative."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Callable, Dict, Optional

from src.medical.case.events import MedxEventType
from src.medical.case.store import MedxCaseStore
from src.medical.fhir.workflow import DEMO06_FINDING_ID
from src.medical.follow_up.models import FindingRecord, FollowUpResult, ImpactKind, ImpactRecord
from src.medical.follow_up.service import FollowUpInboxService
from src.medical.ingestion.pipeline import ingest_fhir_delivery
from src.medical.persistence.store import MedxPersistenceStore
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime
from src.medical.synthetic_case.constants import (
    DEMO06_CASE_ID,
    DEMO06_IMPACT_ID,
    DEMO06_PATIENT_ID,
    DEMO06_RAD_UPSTREAM_ID,
    DEMO06_SOURCE_ADAPTER,
    DEMO06_SOURCE_NAMESPACE,
    DEMO06_TENANT_ID,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.fhir_observations import hba1c_observations_from_bundle, pet_hba1c_payload
from src.medical.synthetic_case.handoff_store import SyntheticCaseHandoffStore
from src.medical.workflow.citation import span_fingerprint
from src.medical.workflow.comparator import SourceLifecycle
from src.medical.workflow.repository import WorkflowRepository
from src.medical.workflow.change_brief_service import MedxChangeBriefService

def _diagnostic_report_from_bundle(bundle: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "DiagnosticReport":
            return res
    return None


def _conclusion_text(bundle: Dict[str, Any]) -> str:
    report = _diagnostic_report_from_bundle(bundle) or {}
    return str(report.get("conclusion") or "")


def _delivery_id(intake_key: str) -> str:
    return f"demo06-{hashlib.sha256(intake_key.encode()).hexdigest()[:16]}"


def consume_pet_source_revision(
    *,
    payload: Dict[str, Any],
    evidence: PatientEvidenceService,
    handoff: SyntheticCaseHandoffStore,
    principal: MedxPrincipal,
) -> Dict[str, Any]:
    bundle = payload["envelope"]["bundle"]
    report = _diagnostic_report_from_bundle(bundle) or {}
    meta = report.get("meta") or {}
    version = str(meta.get("versionId") or "1")
    predecessor = payload.get("predecessor_version")
    conclusion = _conclusion_text(bundle)
    body = f"CONCLUSION:\n{conclusion}"
    intake = evidence.intake(
        principal,
        patient_id=DEMO06_PATIENT_ID,
        source_namespace=DEMO06_SOURCE_NAMESPACE,
        resource_type="DiagnosticReport",
        upstream_id=DEMO06_RAD_UPSTREAM_ID,
        payload={
            "resource_type": "DiagnosticReport",
            "synthetic": True,
            "body": body,
            "conclusion": conclusion,
            "upstream_id": DEMO06_RAD_UPSTREAM_ID,
        },
        upstream_version=version,
        clinical_time=ClinicalTime(
            str(report.get("effectiveDateTime") or "2026-02-18"),
            "date",
            False,
        ),
        predecessor_upstream_version=predecessor,
        amended=bool(predecessor),
    )
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="evidence_revision",
        store_name=f"intake:{payload['intake_key']}",
        external_id=str(intake.revision_id),
    )
    if intake.commit_seq is not None:
        handoff.map_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="pet_head_commit_seq",
            store_name=f"intake:{payload['intake_key']}",
            external_id=str(intake.commit_seq),
        )

    hba1c_rows = hba1c_observations_from_bundle(bundle)
    hba1c_commit: Optional[int] = None
    for row in hba1c_rows:
        lab = evidence.intake(
            principal,
            patient_id=DEMO06_PATIENT_ID,
            source_namespace="urn:medx:intake:lab",
            resource_type="Observation",
            upstream_id=str(row["upstream_id"]),
            payload=pet_hba1c_payload(value=float(row["value"]), unit=str(row["unit"])),
            upstream_version=str(row["upstream_version"]),
            clinical_time=ClinicalTime(str(row["effective"]), "date", False),
            predecessor_upstream_version=predecessor if predecessor else None,
            amended=bool(predecessor),
        )
        if lab.commit_seq is not None:
            hba1c_commit = int(lab.commit_seq)
        handoff.map_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="hba1c_evidence_revision",
            store_name=f"intake:{payload['intake_key']}",
            external_id=str(lab.revision_id),
        )
    if hba1c_commit is not None:
        handoff.map_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="hba1c_commit_seq",
            store_name=f"intake:{payload['intake_key']}",
            external_id=str(hba1c_commit),
        )

    return {
        "revision_id": str(intake.revision_id),
        "outcome": intake.outcome,
        "commit_seq": intake.commit_seq,
        "hba1c_commit_seq": hba1c_commit,
    }


def consume_workflow_finding(
    *,
    payload: Dict[str, Any],
    evidence: PatientEvidenceService,
    workflow_repo: WorkflowRepository,
    handoff: SyntheticCaseHandoffStore,
    principal: MedxPrincipal,
) -> Dict[str, Any]:
    rev_id = handoff.resolve_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="evidence_revision",
        store_name=f"intake:{payload['intake_key']}",
    )
    if not rev_id:
        raise RuntimeError("missing projected evidence revision for workflow finding")
    rev = evidence.get_revision_for_authorization(principal, revision_id=rev_id)
    body = str((rev.get("payload") or {}).get("body") or "")
    conclusion = str((rev.get("payload") or {}).get("conclusion") or "")
    start = body.find(conclusion) if conclusion and body else 0
    if start < 0:
        start = 0
    end = start + len(conclusion) if conclusion else len(body)
    fingerprint = span_fingerprint(body, start=start, end=end) if end > start else ""

    predecessor_finding_rev = payload.get("prior_workflow_finding_revision_id")
    finding = workflow_repo.create_finding_with_revision(
        tenant_id=principal.tenant_id,
        patient_id=DEMO06_PATIENT_ID,
        finding_id=WORKFLOW_FINDING_ID,
        finding_kind="report_derived_candidate",
        claim_type="imaging_follow_up_recommendation",
        claim={
            "statement": "Evaluate incidental pulmonary nodule language in synthetic chest radiograph",
            "derivation": "report_text",
            "verified_observation": False,
        },
        producer_id="demo06-fhir-intake",
        producer_version="1.0.0",
        scope={"patient_id": DEMO06_PATIENT_ID, "case_id": DEMO06_CASE_ID},
        policy_version="medx-clinical-review-2026.01",
        lifecycle_state="pending_review",
        edges=[
            {
                "evidence_revision_id": rev_id,
                "relationship": "supporting",
                "locator": {
                    "kind": "text_span",
                    "passage_field": "body",
                    "start": start,
                    "end": end,
                    "offset_unit": "unicode_codepoint",
                },
                "verification_fingerprint": fingerprint,
            }
        ],
        supersedes_revision_id=predecessor_finding_rev,
    )
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="workflow_finding_revision",
        store_name=f"intake:{payload['intake_key']}",
        external_id=str(finding["revision_id"]),
    )
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="workflow_finding",
        store_name="workflow_findings",
        external_id=WORKFLOW_FINDING_ID,
    )
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="fhir_intake_finding",
        store_name="fhir_intake",
        external_id=DEMO06_FINDING_ID,
    )
    return finding


def consume_follow_up_obligation(
    *,
    payload: Dict[str, Any],
    follow_up: FollowUpInboxService,
    handoff: SyntheticCaseHandoffStore,
) -> Dict[str, Any]:
    conclusion = _conclusion_text(payload["envelope"]["bundle"])
    is_amendment = bool(payload.get("predecessor_version"))
    finding_type = "incidental_pulmonary_nodule"
    recommendation = "CT chest follow-up per incidental nodule protocol (synthetic)"

    if not is_amendment:
        record = FindingRecord(
            finding_id=WORKFLOW_FINDING_ID,
            patient_id=DEMO06_PATIENT_ID,
            finding_type=finding_type,
            conclusion=conclusion,
            revision=1,
            recommendation=recommendation,
        )
        follow_up.seed_finding(record)
        obligation = follow_up.ensure_obligation(
            finding_id=WORKFLOW_FINDING_ID,
            owner_id="care-team-radiologist",
        )
        handoff.map_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="follow_up_obligation",
            store_name="follow_up_inbox",
            external_id=str(obligation.obligation_id),
        )
        return {"obligation": obligation.to_dict(), "seeded": True}

    impact = ImpactRecord(
        impact_id=DEMO06_IMPACT_ID,
        finding_id=WORKFLOW_FINDING_ID,
        patient_id=DEMO06_PATIENT_ID,
        kind=ImpactKind.FINDING_CONCLUSION_AMENDED,
        finding_revision=2,
        summary="Amended radiology conclusion introduces nodule language",
        prior_conclusion=payload.get("prior_conclusion"),
        new_conclusion=conclusion,
    )
    out = follow_up.record_impact(impact)
    obligation = follow_up._repo.get_obligation_by_logical_key(
        DEMO06_PATIENT_ID, WORKFLOW_FINDING_ID, follow_up.policy.policy_id
    )
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="follow_up_obligation",
        store_name="follow_up_inbox",
        external_id=str(obligation.obligation_id) if obligation else "",
    )
    return {"impact": out, "seeded": False}


def consume_case_ledger(
    *,
    payload: Dict[str, Any],
    case_store: MedxCaseStore,
    handoff: SyntheticCaseHandoffStore,
) -> Dict[str, Any]:
    bundle = payload["envelope"]["bundle"]
    report = _diagnostic_report_from_bundle(bundle) or {}
    conclusion = _conclusion_text(bundle)
    meta = report.get("meta") or {}
    version = str(meta.get("versionId") or "1")
    ev_id = f"ev-demo06-rad-{version}"
    rev_id = f"ev-demo06-rad-{version}-r1"
    events = [
        (
            MedxEventType.EVIDENCE_REVISION,
            {
                "evidence_id": ev_id,
                "revision_id": rev_id,
                "passage": conclusion,
                "source_id": DEMO06_SOURCE_ADAPTER,
                "clinical_event_time": str(report.get("effectiveDateTime") or "2026-02-18"),
            },
            str(report.get("effectiveDateTime") or "2026-02-18"),
        ),
        (
            MedxEventType.EVIDENCE_VERSION_SELECTED,
            {"evidence_id": ev_id, "revision_id": rev_id},
            None,
        ),
        (
            MedxEventType.FINDING_REVISION,
            {
                "finding_id": WORKFLOW_FINDING_ID,
                "revision_id": f"{WORKFLOW_FINDING_ID}-r{version}",
                "statement": "Synthetic pulmonary nodule workflow finding",
                "clinical_event_time": str(report.get("effectiveDateTime") or "2026-02-18"),
            },
            str(report.get("effectiveDateTime") or "2026-02-18"),
        ),
    ]
    if payload.get("predecessor_version"):
        events.append(
            (
                MedxEventType.IMPACT_EVENT,
                {
                    "impact_id": DEMO06_IMPACT_ID,
                    "severity": "high",
                    "summary": "Amended report reopens follow-up obligation",
                    "affected_entity_type": "finding",
                    "affected_entity_id": WORKFLOW_FINDING_ID,
                    "caused_by_event_id": payload["intake_key"],
                    "obligation_labels": ["ct_follow_up"],
                },
                None,
            )
        )
        events.append(
            (
                MedxEventType.RECONCILIATION_DECISION,
                {
                    "decision_id": f"recon-{payload['intake_key'][:12]}",
                    "summary": "Amendment aligns PET workflow finding with FHIR intake obligation",
                    "left_entity_id": WORKFLOW_FINDING_ID,
                    "right_entity_id": DEMO06_FINDING_ID,
                    "outcome": "linked",
                },
                None,
            )
        )

    txn = case_store.commit_unit_of_work(DEMO06_CASE_ID, events)
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="case_txn",
        store_name=f"intake:{payload['intake_key']}",
        external_id=str(txn.txn_serial),
    )
    return {"txn_serial": txn.txn_serial}


def consume_persistence_delivery(
    *,
    payload: Dict[str, Any],
    persistence: MedxPersistenceStore,
    handoff: SyntheticCaseHandoffStore,
) -> Dict[str, Any]:
    """Compatibility projection for /workflow/ingest/fhir — same bundle, idempotent delivery_id."""
    envelope = payload["envelope"]
    bundle = envelope["bundle"]
    intake_key = payload["intake_key"]
    opaque = str(envelope.get("import_idempotency_key") or intake_key)
    result = ingest_fhir_delivery(
        persistence,
        tenant_id=DEMO06_TENANT_ID,
        source_id=DEMO06_SOURCE_ADAPTER,
        delivery_id=_delivery_id(intake_key),
        opaque_revision=opaque,
        bundle=bundle,
        revision_seq=int(payload.get("revision_seq") or 1),
        learned_at=payload.get("learned_at"),
        bundle_validation="intake",
    )
    if result.source_revision_key:
        handoff.map_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="persistence_source_revision",
            store_name=f"intake:{intake_key}",
            external_id=str(result.source_revision_key),
        )
    return result.to_dict()


def consume_change_brief_compat(
    *,
    payload: Dict[str, Any],
    change_brief: MedxChangeBriefService,
    handoff: SyntheticCaseHandoffStore,
) -> Dict[str, Any]:
    bundle = payload["envelope"]["bundle"]
    conclusion = _conclusion_text(bundle)
    predecessor = payload.get("predecessor_version")
    fields = {"report.conclusion": conclusion}
    lifecycle = SourceLifecycle.ACTIVE if not predecessor else SourceLifecycle.AMENDED
    pred_rev = payload.get("change_brief_predecessor_id")
    out = change_brief.accept_source_revision(
        patient_id=DEMO06_PATIENT_ID,
        source_id=DEMO06_SOURCE_ADAPTER,
        fields=fields,
        lifecycle=lifecycle,
        predecessor_revision_id=pred_rev,
        amendment_id=str(payload.get("amendment_id") or uuid.uuid4()),
    )
    handoff.map_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="change_brief_revision",
        store_name=f"intake:{payload['intake_key']}",
        external_id=str(out.get("revision_id") or ""),
    )
    return out


CONSUMER_DISPATCH: Dict[str, Callable[..., Dict[str, Any]]] = {
    "pet_source_revision": consume_pet_source_revision,
    "workflow_finding": consume_workflow_finding,
    "follow_up_obligation": consume_follow_up_obligation,
    "case_ledger": consume_case_ledger,
    "persistence_delivery": consume_persistence_delivery,
    "change_brief_compat": consume_change_brief_compat,
}


def build_consumer_payload(
    *,
    envelope: Dict[str, Any],
    intake_key: str,
    import_result: Dict[str, Any],
    prior_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    bundle = envelope["bundle"]
    report = _diagnostic_report_from_bundle(bundle) or {}
    meta = report.get("meta") or {}
    version = str(meta.get("versionId") or "1")
    pred_envelope = (prior_context or {}).get("envelope") if prior_context else None
    prior_conclusion = _conclusion_text(pred_envelope["bundle"]) if pred_envelope else None
    pred_version = None
    if pred_envelope:
        pred_report = _diagnostic_report_from_bundle(pred_envelope["bundle"]) or {}
        pred_meta = pred_report.get("meta") or {}
        pred_version = str(pred_meta.get("versionId") or None)
    revision_seq = 2 if pred_version else 1
    return {
        "intake_key": intake_key,
        "envelope": envelope,
        "import_status": import_result.get("status"),
        "workflow": import_result.get("workflow") or {},
        "predecessor_version": pred_version,
        "prior_conclusion": prior_conclusion,
        "prior_workflow_finding_revision_id": (prior_context or {}).get("workflow_finding_revision_id"),
        "change_brief_predecessor_id": (prior_context or {}).get("change_brief_revision_id"),
        "revision_seq": revision_seq,
        "learned_at": import_result.get("learned_at"),
        "amendment_id": f"amend-{intake_key[:16]}",
    }