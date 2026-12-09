"""S3M specialist producer handoff contracts for MEDX (no model weights required)."""

from src.medical.handoff.specialist_producer import (
    SpecialistProducerContract,
    validate_producer_contract,
)
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract
from src.medical.handoff.routing_arbitration import (
    arbitrate_specialist_producer,
    route_specialist_producer,
)

__all__ = [
    "SpecialistProducerContract",
    "validate_producer_contract",
    "build_deterministic_producer_contract",
    "route_specialist_producer",
    "arbitrate_specialist_producer",
]