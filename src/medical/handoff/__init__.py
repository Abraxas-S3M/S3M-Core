"""S3M specialist producer handoff contracts for MEDX (no model weights required)."""

from src.medical.handoff.specialist_producer import (
    SpecialistProducerContract,
    validate_producer_contract,
)
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract

__all__ = [
    "SpecialistProducerContract",
    "validate_producer_contract",
    "build_deterministic_producer_contract",
]