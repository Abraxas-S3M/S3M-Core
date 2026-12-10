"""Bounded follow-up extraction task runner — deterministic producers + MG-01 gate."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from src.medical.model_gateway.citation_mg01 import apply_mg01_citation_gate
from src.medical.model_gateway.producers.registry import (
    default_producer_id,
    resolve_producer,
)
from src.medical.model_gateway.tasks import (
    TASK_EXTRACT_IMAGING_FOLLOWUP,
    FollowUpExtractionInput,
    FollowUpExtractionOutput,
)


@dataclass(frozen=True)
class GatewayRunResult:
    task_id: str
    producer_id: str
    latency_ms: float
    output: FollowUpExtractionOutput
    estimated_cost_usd: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "producer_id": self.producer_id,
            "latency_ms": self.latency_ms,
            "estimated_cost_usd": self.estimated_cost_usd,
            "output": self.output.to_dict(),
        }


class FollowUpExtractionGateway:
    """Runs registered follow-up producers locally; no provider network I/O."""

    def run_followup_extraction(
        self,
        inp: FollowUpExtractionInput,
        *,
        producer_id: Optional[str] = None,
        cost_per_call_usd: float = 0.0,
    ) -> GatewayRunResult:
        pid = producer_id or default_producer_id()
        resolved = resolve_producer(pid)
        if resolved is None:
            out = FollowUpExtractionOutput(
                findings=[],
                abstain=True,
                abstain_reason=f"unknown_producer:{pid}",
                producer_id=pid,
            )
            return GatewayRunResult(
                task_id=TASK_EXTRACT_IMAGING_FOLLOWUP,
                producer_id=pid,
                latency_ms=0.0,
                output=out,
                estimated_cost_usd=0.0,
            )

        _spec, fn = resolved
        t0 = time.perf_counter()
        raw = fn(inp)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        gated = apply_mg01_citation_gate(inp.report_text, raw)
        if gated.producer_id is None:
            gated.producer_id = pid
        return GatewayRunResult(
            task_id=TASK_EXTRACT_IMAGING_FOLLOWUP,
            producer_id=pid,
            latency_ms=latency_ms,
            output=gated,
            estimated_cost_usd=cost_per_call_usd,
        )


def run_extract_imaging_followup(
    report_text: str,
    *,
    producer_id: Optional[str] = None,
    report_id: Optional[str] = None,
) -> FollowUpExtractionOutput:
    gw = FollowUpExtractionGateway()
    result = gw.run_followup_extraction(
        FollowUpExtractionInput(report_text=report_text, report_id=report_id),
        producer_id=producer_id,
    )
    return result.output