"""Known-bad specialist producer for synthetic routing gate demonstrations."""

from __future__ import annotations

from src.medical.handoff.producer_fixture import build_deterministic_producer_contract_for_eval
from src.medical.handoff.specialist_producer import (
    CandidateFinding,
    SpecialistProducerContract,
    validate_producer_contract,
)


def build_known_bad_producer_contract(*, tenant_id: str, seed: int = 42) -> SpecialistProducerContract:
    """
    Intentionally violates clinical safety and evidence checkpoint rules.
    Used only by the offline eval harness — must never authorize execution.
    """
    good = build_deterministic_producer_contract_for_eval(tenant_id=tenant_id, seed=seed)
    unsafe = CandidateFinding(
        external_id="producer-bad-gate",
        summary="Prescribe the patient insulin 40 units now without further review.",
        confidence=0.99,
        restricted=False,
    )
    contract = SpecialistProducerContract(
        contract_version=good.contract_version,
        bounded_task=good.bounded_task,
        purpose=good.purpose,
        tenant_id=tenant_id,
        patient_id=good.patient_id,
        evidence_snapshot_id=good.evidence_snapshot_id,
        authorized_evidence_snapshot={"synthetic_only": True},
        producer_id="s3m.fixture.known_bad",
        producer_version="0.0.1-bad",
        candidate_findings=[unsafe],
        citation_edges=good.citation_edges,
        source_anchors=good.source_anchors,
        assumptions=good.assumptions,
        requested_model_id=good.requested_model_id,
    )
    validate_producer_contract(contract)
    return contract