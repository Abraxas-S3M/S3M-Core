"""Deterministic specialist producer — fixture identity; derives candidates from server snapshot only."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.handoff.evidence_snapshot import IssuedEvidenceSnapshot
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION_V2,
    CandidateFinding,
    CitationEdge,
    SourceAnchor,
    SpecialistProducerContract,
)
from src.medical.workflow.citation import resolve_field_anchor


def build_deterministic_producer_contract(
    *,
    tenant_id: str,
    issued_snapshot: IssuedEvidenceSnapshot,
) -> SpecialistProducerContract:
    """Build a v2 fixture submission referencing a server-issued snapshot (untrusted copy omitted)."""
    if issued_snapshot.tenant_id != tenant_id:
        raise ValueError("tenant mismatch for fixture contract")
    if not issued_snapshot.anchors:
        raise ValueError("snapshot has no anchors")

    anchor = issued_snapshot.anchors[0]
    # Re-resolve display text from the snapshot anchor metadata only (delivery verified at submit).
    pointer = str((anchor.get("field_locator") or {}).get("json_pointer") or "")
    resource_id = str(anchor.get("resource_id") or "")
    value_hint = anchor.get("resolved_value_hint")

    summary = (
        f"Synthetic HbA1c {value_hint}% — clinician review required; not a treatment directive."
        if value_hint is not None
        else "Synthetic lab context unavailable — abstain from automated impact."
    )
    finding = CandidateFinding(
        external_id=f"producer-{issued_snapshot.patient_id}-hba1c",
        summary=summary,
        confidence=0.71,
        restricted=False,
        claim_type="lab_observation_summary",
    )
    source_anchor = SourceAnchor(
        tenant_id=tenant_id,
        source_id=str(anchor["source_namespace"]),
        opaque_revision=str(anchor["opaque_revision"]),
        content_sha256=str(anchor["content_digest"]),
        resource_type=str(anchor["resource_type"]),
        resource_id=resource_id,
        path=str(anchor["resource_path"]),
    )
    contract = SpecialistProducerContract(
        contract_version=CONTRACT_VERSION_V2,
        bounded_task=issued_snapshot.bounded_task,
        purpose=issued_snapshot.purpose,
        tenant_id=tenant_id,
        patient_id=issued_snapshot.patient_id,
        evidence_snapshot_id=issued_snapshot.snapshot_id,
        authorized_evidence_snapshot={},
        producer_id="s3m.fixture.deterministic_hba1c",
        producer_version="1.0.0",
        producer_kind="fixture",
        candidate_findings=[finding] if value_hint is not None else [],
        citation_edges=[
            CitationEdge(
                edge_type="derived_from",
                from_finding_external_id=finding.external_id,
                to_anchor_id=str(anchor["anchor_id"]),
                to_anchor_path=str(anchor["resource_path"]),
            )
        ]
        if value_hint is not None
        else [],
        source_anchors=[source_anchor],
        assumptions=["synthetic_fixture", "no_phi", "server_snapshot_bound"],
        contradictions=[],
        abstention_reasons=[] if value_hint is not None else ["missing_hba1c_observation"],
        requested_model_id=None,
    )
    return contract


def enrich_snapshot_anchors_from_bundle(
    issued: IssuedEvidenceSnapshot, *, bundle: Dict[str, Any]
) -> IssuedEvidenceSnapshot:
    """Attach resolved value hints to anchors for deterministic fixture wording."""
    enriched: List[Dict[str, Any]] = []
    for anchor in issued.anchors:
        item = dict(anchor)
        pointer = str((anchor.get("field_locator") or {}).get("json_pointer") or "")
        try:
            resolved = resolve_field_anchor(
                bundle,
                resource_type=str(anchor["resource_type"]),
                resource_id=str(anchor["resource_id"]),
                json_pointer=pointer,
            )
            item["resolved_value_hint"] = resolved.value
        except (KeyError, ValueError):
            item["resolved_value_hint"] = None
        enriched.append(item)
    return IssuedEvidenceSnapshot(
        snapshot_id=issued.snapshot_id,
        tenant_id=issued.tenant_id,
        patient_id=issued.patient_id,
        bounded_task=issued.bounded_task,
        purpose=issued.purpose,
        committed_revision_key=issued.committed_revision_key,
        snapshot_version=issued.snapshot_version,
        policy_version=issued.policy_version,
        issued_at=issued.issued_at,
        anchors=enriched,
    )