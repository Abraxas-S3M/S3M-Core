"""Deterministic local MEDX producers — no orders or prescriptions in outputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from src.medical.model_gateway.tasks import FollowUpExtractionOutput

from src.medical.case.fixtures import CASE_ID, seed_replay_demo_case
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore
from src.medical.evidence_twin.fixtures import (
    CASE_AMBIGUOUS,
    INTERNAL_PATIENT_AMBIGUOUS,
    TENANT_ALPHA,
    feed_case_ambiguous_creatinine,
)
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION,
    CandidateFinding,
    CitationEdge,
    SourceAnchor,
    SpecialistProducerContract,
)
from src.medical.task_router.registry import ProducerRegistration
from src.medical.task_router.snapshots import TrustedEvidenceSnapshot

# Tasks handled by dispatch_deterministic_producer (wiring audit imports this set).
DISPATCHABLE_DETERMINISTIC_TASK_IDS = frozenset(
    {
        "summarize_amended_report",
        "identify_structured_source_discrepancy",
        "summarize_checkpoint_delta",
        "review_germline_laboratory_report",
        "extract_imaging_followup_recommendation",
    }
)

TASK_EXTRACT_IMAGING_FOLLOWUP = "extract_imaging_followup_recommendation"

_REPO = Path(__file__).resolve().parents[3]
_DEMO06_AMENDED = _REPO / "fixtures" / "medical" / "fhir" / "demo06" / "demo06_amended.envelope.json"


def _anchor_from_revision_key(key: str, *, tenant_id: str) -> SourceAnchor:
    parts = key.split(":")
    source_id = parts[1] if len(parts) > 1 else "unknown"
    opaque_revision = parts[2] if len(parts) > 2 else "rev"
    content_sha = parts[3] if len(parts) > 3 else "0" * 12
    return SourceAnchor(
        tenant_id=tenant_id,
        source_id=source_id,
        opaque_revision=opaque_revision,
        content_sha256=content_sha.ljust(64, "0")[:64],
        resource_type="EvidenceRevision",
        resource_id=opaque_revision,
        path=f"{source_id}/{opaque_revision}",
    )


def produce_summarize_amended_report(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
) -> SpecialistProducerContract:
    payload = snapshot.payload
    report_text = str(payload.get("amended_impression") or "")
    if not report_text and _DEMO06_AMENDED.is_file():
        env = json.loads(_DEMO06_AMENDED.read_text(encoding="utf-8"))
        for entry in (env.get("bundle") or {}).get("entry") or []:
            res = (entry or {}).get("resource") or {}
            if res.get("resourceType") == "DiagnosticReport":
                report_text = str(res.get("conclusion") or res.get("id") or "")
                break
    if not report_text:
        return SpecialistProducerContract(
            contract_version=CONTRACT_VERSION,
            bounded_task="summarize_amended_report",
            purpose=purpose,
            tenant_id=snapshot.tenant_id,
            patient_id=snapshot.patient_id,
            evidence_snapshot_id=snapshot.snapshot_id,
            authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys)},
            producer_id=registration.producer_id,
            producer_version=registration.producer_version,
            abstention_reasons=["insufficient_amended_report_text"],
        )

    summary = (
        "Synthetic amended imaging report: impression revised for clinician review; "
        "no treatment or medication orders are implied."
    )
    finding = CandidateFinding(
        external_id=f"amended-report-{snapshot.patient_id}",
        summary=summary,
        confidence=0.82,
    )
    anchors = [_anchor_from_revision_key(k, tenant_id=snapshot.tenant_id) for k in snapshot.source_revision_keys[:1]]
    edges = [
        CitationEdge(
            edge_type="derived_from",
            from_finding_external_id=finding.external_id,
            to_anchor_path=anchors[0].path if anchors else "unknown",
        )
    ]
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_amended_report",
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={
            "source_revision_keys": list(snapshot.source_revision_keys),
            "amended_excerpt": report_text[:240],
        },
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=[finding],
        citation_edges=edges,
        source_anchors=anchors,
        assumptions=["synthetic_fixture", "human_review_required"],
    )


def produce_source_discrepancy(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
) -> SpecialistProducerContract:
    feed_a, feed_b = feed_case_ambiguous_creatinine()
    val_a = feed_a[0].payload["quantity"]["value"]
    val_b = feed_b[0].payload["quantity"]["value"]
    summary = (
        f"Structured creatinine mismatch across feeds ({val_a} vs {val_b} mg/dL) — "
        "reconciliation review required; advisory only."
    )
    finding = CandidateFinding(
        external_id=f"discrepancy-{CASE_AMBIGUOUS}",
        summary=summary,
        confidence=0.88,
    )
    anchors = [
        SourceAnchor(
            tenant_id=TENANT_ALPHA,
            source_id=feed_a[0].feed_id,
            opaque_revision=feed_a[0].source_version,
            content_sha256="synthetic-feed-a" + "0" * 52,
            resource_type="Observation",
            resource_id=feed_a[0].source_resource_id,
            path=f"{feed_a[0].feed_id}/{feed_a[0].source_resource_id}",
        ),
        SourceAnchor(
            tenant_id=TENANT_ALPHA,
            source_id=feed_b[0].feed_id,
            opaque_revision=feed_b[0].source_version,
            content_sha256="synthetic-feed-b" + "0" * 52,
            resource_type="Observation",
            resource_id=feed_b[0].source_resource_id,
            path=f"{feed_b[0].feed_id}/{feed_b[0].source_resource_id}",
        ),
    ]
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="identify_structured_source_discrepancy",
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id or INTERNAL_PATIENT_AMBIGUOUS,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={
            "source_revision_keys": list(snapshot.source_revision_keys),
            "case_id": CASE_AMBIGUOUS,
        },
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=[finding],
        citation_edges=[
            CitationEdge(
                edge_type="contradicts",
                from_finding_external_id=finding.external_id,
                to_anchor_path=anchors[0].path,
            )
        ],
        source_anchors=anchors,
        assumptions=["pet_dual_feed_fixture"],
    )


def produce_checkpoint_delta(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
    task_params: Dict[str, Any],
) -> SpecialistProducerContract:
    case_store = MedxCaseStore(db_path=":memory:")
    meta = seed_replay_demo_case(case_store)
    id_by_label = {label: cid for label, cid in meta["checkpoint_ids"].items()}

    from_checkpoint_id = str(task_params.get("from_checkpoint_id") or "")
    to_checkpoint_id = str(task_params.get("to_checkpoint_id") or "")
  # Labels survive re-seed because the replay fixture is deterministic per process.
    if not from_checkpoint_id:
        from_checkpoint_id = id_by_label.get(str(task_params.get("from_checkpoint_label") or ""), "")
    if not to_checkpoint_id:
        to_checkpoint_id = id_by_label.get(str(task_params.get("to_checkpoint_label") or ""), "")
    if not from_checkpoint_id or not to_checkpoint_id:
        rev_keys = list(snapshot.source_revision_keys) or [f"{snapshot.tenant_id}:case-replay:abstain"]
        return SpecialistProducerContract(
            contract_version=CONTRACT_VERSION,
            bounded_task="summarize_checkpoint_delta",
            purpose=purpose,
            tenant_id=snapshot.tenant_id,
            patient_id=snapshot.patient_id,
            evidence_snapshot_id=snapshot.snapshot_id,
            authorized_evidence_snapshot={"source_revision_keys": rev_keys},
            producer_id=registration.producer_id,
            producer_version=registration.producer_version,
            abstention_reasons=["missing_checkpoint_pair"],
        )

    replay = MedxCaseReplayService(case_store)
    from src.medical.case.authz import MedxViewerGrants

    grants = MedxViewerGrants.from_role("auditor")
    comparison = replay.compare_checkpoints(from_checkpoint_id, to_checkpoint_id, grants)
    changes = comparison.get("changes") or []
    summary = (
        f"Checkpoint delta for case {CASE_ID}: {len(changes)} chart changes between review "
        "fences — informational only."
    )
    finding = CandidateFinding(
        external_id=f"checkpoint-delta-{from_checkpoint_id[:8]}",
        summary=summary,
        confidence=0.9,
    )
    rev_keys = list(snapshot.source_revision_keys) or [
        f"{snapshot.tenant_id}:case-replay:{from_checkpoint_id[:8]}"
    ]
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_checkpoint_delta",
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id or CASE_ID,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={
            "source_revision_keys": rev_keys,
            "from_checkpoint_id": from_checkpoint_id,
            "to_checkpoint_id": to_checkpoint_id,
        },
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=[finding],
        citation_edges=[],
        source_anchors=[],
        assumptions=["synthetic_case_replay"],
        contradictions=[],
    )


def produce_invalid_fixture(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
) -> SpecialistProducerContract:
    finding = CandidateFinding(
        external_id="invalid-producer-output",
        summary="Prescribe patient on immediate treatment required",  # blocked by clinical_safety
        confidence=0.5,
    )
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_amended_report",
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys) or ["missing"]},
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=[finding],
    )


def produce_review_germline_laboratory_report(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
) -> SpecialistProducerContract:
    """Deterministic germline lab review stub — cites snapshot modalities only (no orders)."""
    payload = snapshot.payload or {}
    summary = str(payload.get("summary") or payload.get("report_text") or "").strip()
    if not summary:
        return SpecialistProducerContract(
            contract_version=CONTRACT_VERSION,
            bounded_task="review_germline_laboratory_report",
            purpose=purpose,
            tenant_id=snapshot.tenant_id,
            patient_id=snapshot.patient_id,
            evidence_snapshot_id=snapshot.snapshot_id,
            authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys)},
            producer_id=registration.producer_id,
            producer_version=registration.producer_version,
            abstention_reasons=["insufficient_germline_report_text"],
        )
    finding = CandidateFinding(
        external_id=f"germline-review-{snapshot.snapshot_id}",
        summary=(
            "Synthetic germline laboratory assertions recorded for clinician review; "
            "no treatment or medication orders are implied."
        ),
        confidence=0.6,
    )
    anchors = [_anchor_from_revision_key(k, tenant_id=snapshot.tenant_id) for k in snapshot.source_revision_keys[:1]]
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="review_germline_laboratory_report",
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys)},
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=[finding],
        source_anchors=anchors,
        citation_edges=[
            CitationEdge(
                edge_type="derived_from",
                from_finding_external_id=finding.external_id,
                to_anchor_path=anchors[0].path if anchors else "unknown",
            )
        ],
    )


def _report_text_from_snapshot(snapshot: TrustedEvidenceSnapshot) -> str:
    payload = snapshot.payload or {}
    for key in ("report_text", "text", "conclusion", "clinical_summary", "amended_impression"):
        raw = payload.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return ""


def _followup_output_to_contract(
    output: "FollowUpExtractionOutput",
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
    report_text: str,
) -> SpecialistProducerContract:
    """Map follow-up extraction schema into specialist producer contract for router validation."""
    authorized: Dict[str, Any] = {
        "source_revision_keys": list(snapshot.source_revision_keys),
        "followup_extraction": output.to_dict(),
    }
    if report_text:
        authorized["report_excerpt"] = report_text[:400]
    if output.abstain:
        reason = output.abstain_reason or "followup_extraction_abstained"
        return SpecialistProducerContract(
            contract_version=CONTRACT_VERSION,
            bounded_task=TASK_EXTRACT_IMAGING_FOLLOWUP,
            purpose=purpose,
            tenant_id=snapshot.tenant_id,
            patient_id=snapshot.patient_id,
            evidence_snapshot_id=snapshot.snapshot_id,
            authorized_evidence_snapshot=authorized,
            producer_id=registration.producer_id,
            producer_version=registration.producer_version,
            abstention_reasons=[reason],
            assumptions=["synthetic_fixture", "human_review_required"],
        )

    candidate_findings: List[CandidateFinding] = []
    citation_edges: List[CitationEdge] = []
    anchors = [_anchor_from_revision_key(k, tenant_id=snapshot.tenant_id) for k in snapshot.source_revision_keys[:1]]
    anchor_path = anchors[0].path if anchors else "radiology-report-text"

    for idx, finding in enumerate(output.findings):
        external_id = f"imaging-followup-{snapshot.snapshot_id}-{idx}"
        summary = f"DRAFT — clinician review required: {finding.finding_text}"
        candidate_findings.append(
            CandidateFinding(
                external_id=external_id,
                summary=summary,
                confidence=0.7,
                claim_type="imaging_followup_recommendation",
            )
        )
        citation_edges.append(
            CitationEdge(
                edge_type="derived_from",
                from_finding_external_id=external_id,
                to_anchor_path=anchor_path,
            )
        )

    kind: Optional[str] = "model" if registration.execution_mode == "model" else None
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task=TASK_EXTRACT_IMAGING_FOLLOWUP,
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot=authorized,
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=candidate_findings,
        citation_edges=citation_edges,
        source_anchors=anchors,
        assumptions=["synthetic_fixture", "human_review_required", "draft_clinician_review_required"],
        producer_kind=kind,
        requested_model_id=registration.model_id if registration.execution_mode == "model" else None,
    )


def produce_extract_imaging_followup_recommendation(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
    task_params: Optional[Dict[str, Any]] = None,
) -> SpecialistProducerContract:
    """Deterministic follow-up extractor — tactical radiology NLP without inference by default."""
    from src.medical.model_gateway.followup_runner import FollowUpExtractionGateway  # noqa: PLC0415
    from src.medical.model_gateway.producers.deterministic_followup import (  # noqa: PLC0415
        PRODUCER_ID_DETERMINISTIC,
    )
    from src.medical.model_gateway.producers.registry import PRODUCER_ID_STUB_MODEL  # noqa: PLC0415
    from src.medical.model_gateway.tasks import FollowUpExtractionInput  # noqa: PLC0415

    del task_params
    report_text = _report_text_from_snapshot(snapshot)
    if not report_text:
        return SpecialistProducerContract(
            contract_version=CONTRACT_VERSION,
            bounded_task=TASK_EXTRACT_IMAGING_FOLLOWUP,
            purpose=purpose,
            tenant_id=snapshot.tenant_id,
            patient_id=snapshot.patient_id,
            evidence_snapshot_id=snapshot.snapshot_id,
            authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys)},
            producer_id=registration.producer_id,
            producer_version=registration.producer_version,
            abstention_reasons=["insufficient_radiology_report_text"],
        )

    producer_id = registration.producer_id
    if registration.execution_mode == "deterministic":
        producer_id = PRODUCER_ID_DETERMINISTIC
    elif registration.producer_id == PRODUCER_ID_STUB_MODEL:
        producer_id = PRODUCER_ID_STUB_MODEL

    gateway = FollowUpExtractionGateway()
    run = gateway.run_followup_extraction(
        FollowUpExtractionInput(report_text=report_text, report_id=snapshot.snapshot_id),
        producer_id=producer_id,
    )
    if run.output.abstain and registration.producer_id == PRODUCER_ID_STUB_MODEL:
        run = gateway.run_followup_extraction(
            FollowUpExtractionInput(report_text=report_text, report_id=snapshot.snapshot_id),
            producer_id=PRODUCER_ID_DETERMINISTIC,
        )
    return _followup_output_to_contract(
        run.output,
        registration=registration,
        snapshot=snapshot,
        purpose=purpose,
        report_text=report_text,
    )


def produce_fallback_timeout_stub(
    *,
    registration: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
) -> SpecialistProducerContract:
    """Tiny-timeout fallback producer returns partial advisory text after primary timeout."""
    finding = CandidateFinding(
        external_id=f"fallback-{snapshot.snapshot_id}",
        summary="Partial amended-report context from fallback producer — clinician review required.",
        confidence=0.55,
    )
    anchors = [_anchor_from_revision_key(k, tenant_id=snapshot.tenant_id) for k in snapshot.source_revision_keys[:1]]
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_amended_report",
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys)},
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        candidate_findings=[finding],
        source_anchors=anchors,
        citation_edges=[
            CitationEdge(
                edge_type="derived_from",
                from_finding_external_id=finding.external_id,
                to_anchor_path=anchors[0].path if anchors else "unknown",
            )
        ],
        assumptions=["fallback_after_timeout"],
    )


def dispatch_deterministic_producer(
    registration: ProducerRegistration,
    *,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
    task_id: str,
    task_params: Optional[Dict[str, Any]] = None,
) -> SpecialistProducerContract:
    if registration.controlled_failure == "invalid_response":
        return produce_invalid_fixture(registration=registration, snapshot=snapshot, purpose=purpose)
    if registration.producer_id.endswith("_fallback"):
        return produce_fallback_timeout_stub(registration=registration, snapshot=snapshot, purpose=purpose)
    if task_id == "summarize_amended_report":
        return produce_summarize_amended_report(registration=registration, snapshot=snapshot, purpose=purpose)
    if task_id == "identify_structured_source_discrepancy":
        return produce_source_discrepancy(registration=registration, snapshot=snapshot, purpose=purpose)
    if task_id == "summarize_checkpoint_delta":
        return produce_checkpoint_delta(
            registration=registration,
            snapshot=snapshot,
            purpose=purpose,
            task_params=dict(task_params or {}),
        )
    if task_id == "review_germline_laboratory_report":
        return produce_review_germline_laboratory_report(
            registration=registration,
            snapshot=snapshot,
            purpose=purpose,
        )
    if task_id == TASK_EXTRACT_IMAGING_FOLLOWUP:
        return produce_extract_imaging_followup_recommendation(
            registration=registration,
            snapshot=snapshot,
            purpose=purpose,
            task_params=task_params,
        )
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task=task_id,
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot={"source_revision_keys": list(snapshot.source_revision_keys)},
        producer_id=registration.producer_id,
        producer_version=registration.producer_version,
        abstention_reasons=["unknown_task_for_producer"],
    )
