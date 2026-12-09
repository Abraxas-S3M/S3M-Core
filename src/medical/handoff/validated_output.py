"""Validated specialist outputs (Prompt 14) — structured claims after deterministic validation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List

from src.medical.handoff.claim_types import StructuredClaim
from src.medical.handoff.specialist_producer import (
    SpecialistProducerContract,
    validate_producer_contract,
)


@dataclass
class ValidatedSpecialistOutput:
    """Producer bundle that passed validation and carries structured claims for arbitration."""

    output_id: str
    tenant_id: str
    patient_id: str
    evidence_snapshot_id: str
    producer_id: str
    producer_version: str
    structured_claims: List[StructuredClaim] = field(default_factory=list)
    validation_results: List[Dict[str, Any]] = field(default_factory=list)
    validation_passed: bool = False
    contract_dict: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "output_id": self.output_id,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "evidence_snapshot_id": self.evidence_snapshot_id,
            "producer_id": self.producer_id,
            "producer_version": self.producer_version,
            "structured_claims": [c.to_dict() for c in self.structured_claims],
            "validation_results": self.validation_results,
            "validation_passed": self.validation_passed,
        }


def materialize_validated_output(
    contract: SpecialistProducerContract,
    *,
    structured_claims: List[StructuredClaim],
    output_id: str | None = None,
) -> ValidatedSpecialistOutput:
    """Validate contract and attach structured claims; fails closed when validation fails."""
    results = validate_producer_contract(contract)
    result_dicts = [r.to_dict() for r in results]
    critical_failed = any(
        not r.passed
        for r in results
        if r.check
        in {
            "contract_version",
            "bounded_task",
            "evidence_snapshot",
            "model_inference_allowed",
        }
        or r.check.startswith("clinical_safety:")
    )
    safety_failed = any(
        not r.passed for r in results if r.check.startswith("clinical_safety:")
    )
    passed = not critical_failed and not safety_failed
    return ValidatedSpecialistOutput(
        output_id=output_id or str(uuid.uuid4()),
        tenant_id=contract.tenant_id,
        patient_id=contract.patient_id,
        evidence_snapshot_id=contract.evidence_snapshot_id,
        producer_id=contract.producer_id,
        producer_version=contract.producer_version,
        structured_claims=structured_claims,
        validation_results=result_dicts,
        validation_passed=passed,
        contract_dict=contract.to_dict(),
    )


def claims_from_contract_body(body: Dict[str, Any]) -> List[StructuredClaim]:
    raw = body.get("structured_claims") or []
    return [StructuredClaim.from_dict(dict(x)) for x in raw if isinstance(x, dict)]