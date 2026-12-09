"""Deterministic specialist producer — derives candidates from synthetic FHIR only."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION,
    CandidateFinding,
    CitationEdge,
    SourceAnchor,
    SpecialistProducerContract,
    validate_producer_contract,
)
from src.medical.ingestion.pipeline import _bundle_sha256


def build_deterministic_producer_contract(
    *,
    tenant_id: str,
    seed: int,
    source_id: str = "synthea",
    opaque_revision: str = "rev-demo",
    evidence_snapshot_id: Optional[str] = None,
) -> SpecialistProducerContract:
    synth = generate_synthetic_bundle(seed)
    bundle = synth.bundle
    content_sha = _bundle_sha256(bundle)
    hba1c_entry: Dict[str, Any] | None = None
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "Observation" and "hba1c" in str(res.get("id", "")):
            hba1c_entry = res
            break

    anchor = SourceAnchor(
        tenant_id=tenant_id,
        source_id=source_id,
        opaque_revision=opaque_revision,
        content_sha256=content_sha,
        resource_type="Observation",
        resource_id=str(hba1c_entry.get("id") if hba1c_entry else "obs-unknown"),
        path=f"Observation/{hba1c_entry.get('id') if hba1c_entry else 'obs-unknown'}",
    )
    value = None
    if hba1c_entry:
        vq = hba1c_entry.get("valueQuantity") or {}
        value = vq.get("value")
    summary = (
        f"Synthetic HbA1c {value}% — clinician review required; not a treatment directive."
        if value is not None
        else "Synthetic lab context unavailable — abstain from automated impact."
    )
    finding = CandidateFinding(
        external_id=f"producer-{synth.patient_id}-hba1c",
        summary=summary,
        confidence=0.71,
        restricted=False,
    )
    rev_key = f"{tenant_id}:{source_id}:{opaque_revision}:{content_sha[:12]}"
    contract = SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        tenant_id=tenant_id,
        patient_id=synth.patient_id,
        evidence_snapshot_id=evidence_snapshot_id or f"snapshot-{seed}",
        authorized_evidence_snapshot={
            "synthetic_only": True,
            "source_revision_keys": [rev_key],
            "patient_id": synth.patient_id,
            "seed": seed,
        },
        producer_id="s3m.fixture.deterministic_hba1c",
        producer_version="1.0.0",
        candidate_findings=[finding],
        citation_edges=[
            CitationEdge(
                edge_type="derived_from",
                from_finding_external_id=finding.external_id,
                to_anchor_path=anchor.path,
            )
        ],
        source_anchors=[anchor],
        assumptions=["synthetic_fixture", "no_phi"],
        contradictions=[],
        abstention_reasons=[] if value is not None else ["missing_hba1c_observation"],
        requested_model_id="medgemma_2_e4b",
    )
    validate_producer_contract(contract)
    return contract