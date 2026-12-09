"""S3M specialist producer handoff contracts for MEDX (no model weights required)."""

from src.medical.handoff.evidence_snapshot import issue_evidence_snapshot
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION_V2,
    SpecialistProducerContract,
    validate_producer_contract,
)
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract
from src.medical.handoff.routing_arbitration import (
    arbitrate_specialist_producer,
    route_specialist_producer,
)

__all__ = [
    "CONTRACT_VERSION_V2",
    "SpecialistProducerContract",
    "validate_producer_contract",
    "build_deterministic_producer_contract",
    "issue_evidence_snapshot",
    "route_specialist_producer",
    "arbitrate_specialist_producer",
]