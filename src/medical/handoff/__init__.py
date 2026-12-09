"""S3M specialist producer handoff contracts for MEDX (no model weights required)."""

from src.medical.handoff.arbitration_service import EvidenceArbitrationService, get_evidence_arbitration_service
from src.medical.handoff.claim_types import ClaimRelationship, MedxStructuredClaimType, StructuredClaim
from src.medical.handoff.evidence_snapshot import issue_evidence_snapshot
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract
from src.medical.handoff.radiology_arbitration_fixture import build_synthetic_radiology_amendment_batch
from src.medical.handoff.routing_arbitration import (
    arbitrate_specialist_producer,
    route_specialist_producer,
)
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION_V2,
    SpecialistProducerContract,
    validate_producer_contract,
)
from src.medical.handoff.validated_output import ValidatedSpecialistOutput, materialize_validated_output

__all__ = [
    "CONTRACT_VERSION_V2",
    "ClaimRelationship",
    "EvidenceArbitrationService",
    "MedxStructuredClaimType",
    "SpecialistProducerContract",
    "StructuredClaim",
    "ValidatedSpecialistOutput",
    "arbitrate_specialist_producer",
    "build_deterministic_producer_contract",
    "build_synthetic_radiology_amendment_batch",
    "get_evidence_arbitration_service",
    "issue_evidence_snapshot",
    "materialize_validated_output",
    "route_specialist_producer",
    "validate_producer_contract",
]