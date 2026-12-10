"""Producer catalog for extract_imaging_followup_recommendation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from src.medical.model_gateway.producers.deterministic_followup import (  # noqa: F401
    PRODUCER_ID_DETERMINISTIC,
    produce_deterministic_followup,
)

__all__ = ["PRODUCER_ID_DETERMINISTIC", "PRODUCER_ID_STUB_MODEL", "FollowUpProducerSpec"]
from src.medical.model_gateway.tasks import FollowUpExtractionInput, FollowUpExtractionOutput

ProducerFn = Callable[[FollowUpExtractionInput], FollowUpExtractionOutput]

PRODUCER_ID_STUB_MODEL = "s3m.stub.model.extract_imaging_followup"


@dataclass(frozen=True)
class FollowUpProducerSpec:
    producer_id: str
    kind: str  # deterministic | external_model
    version: str
    requires_synthetic_dataset: bool

    def to_dict(self) -> Dict[str, str]:
        return {
            "producer_id": self.producer_id,
            "kind": self.kind,
            "version": self.version,
            "requires_synthetic_dataset": str(self.requires_synthetic_dataset).lower(),
        }


_REGISTRY: Dict[str, tuple[FollowUpProducerSpec, ProducerFn]] = {
    PRODUCER_ID_DETERMINISTIC: (
        FollowUpProducerSpec(
            producer_id=PRODUCER_ID_DETERMINISTIC,
            kind="deterministic",
            version="1.0.0",
            requires_synthetic_dataset=False,
        ),
        produce_deterministic_followup,
    ),
}


def register_stub_model_producer(fn: ProducerFn) -> None:
    _REGISTRY[PRODUCER_ID_STUB_MODEL] = (
        FollowUpProducerSpec(
            producer_id=PRODUCER_ID_STUB_MODEL,
            kind="external_model",
            version="0.0.0-stub",
            requires_synthetic_dataset=True,
        ),
        fn,
    )


def list_followup_producers() -> List[FollowUpProducerSpec]:
    return [spec for spec, _ in _REGISTRY.values()]


def resolve_producer(producer_id: str) -> Optional[tuple[FollowUpProducerSpec, ProducerFn]]:
    return _REGISTRY.get(producer_id)


def default_producer_id() -> str:
    return PRODUCER_ID_DETERMINISTIC