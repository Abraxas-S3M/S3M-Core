"""Model gateway producers (deterministic baseline and provider stubs)."""

from src.medical.model_gateway.producers.deterministic_followup import (
    PRODUCER_ID_DETERMINISTIC,
    produce_deterministic_followup,
)
from src.medical.model_gateway.producers.registry import (
    FollowUpProducerSpec,
    list_followup_producers,
    resolve_producer,
)

__all__ = [
    "PRODUCER_ID_DETERMINISTIC",
    "FollowUpProducerSpec",
    "produce_deterministic_followup",
    "list_followup_producers",
    "resolve_producer",
]