"""Medical board evidence packets for clinician completion (MX-27)."""

from __future__ import annotations

from typing import List, Sequence

from src.medical.military.models import (
    CommanderBoardSummary,
    EvidenceCitation,
    ExposureEvent,
    FunctionalLimitRef,
    MedicalBoardCondition,
    MedicalBoardPacket,
    TimelineEntry,
)


def build_packet(
    *,
    packet_id: str,
    patient_ref: str,
    timeline: Sequence[TimelineEntry],
    exposures: Sequence[ExposureEvent],
    conditions: Sequence[MedicalBoardCondition],
    functional_limits: Sequence[FunctionalLimitRef],
) -> MedicalBoardPacket:
    _require_citations(timeline, exposures, conditions, functional_limits)
    return MedicalBoardPacket(
        packet_id=packet_id,
        patient_ref=patient_ref,
        timeline=list(timeline),
        exposures=list(exposures),
        conditions=list(conditions),
        functional_limits=list(functional_limits),
    )


def commander_summary(packet: MedicalBoardPacket) -> CommanderBoardSummary:
    """Strip diagnosis-bearing fields before commanders review deployment impact."""
    return CommanderBoardSummary(
        packet_id=packet.packet_id,
        patient_ref=packet.patient_ref,
        timeline=list(packet.timeline),
        exposure_count=len(packet.exposures),
        functional_limit_count=len(packet.functional_limits),
    )


def _require_citations(
    timeline: Sequence[TimelineEntry],
    exposures: Sequence[ExposureEvent],
    conditions: Sequence[MedicalBoardCondition],
    functional_limits: Sequence[FunctionalLimitRef],
) -> None:
    missing: List[str] = []
    for entry in timeline:
        if not entry.citations:
            missing.append(f"timeline:{entry.entry_id}")
    for cond in conditions:
        if not cond.citations:
            missing.append(f"condition:{cond.condition_id}")
    for limit in functional_limits:
        if not limit.citations:
            missing.append(f"functional_limit:{limit.limit_id}")
    if exposures and not timeline:
        missing.append("exposure_timeline_link")
    if missing:
        raise ValueError(f"medical_board_missing_citations:{','.join(missing)}")


def sample_citation(citation_id: str, *, source_type: str, source_ref: str, label: str) -> EvidenceCitation:
    return EvidenceCitation(
        citation_id=citation_id,
        source_type=source_type,
        source_ref=source_ref,
        label=label,
    )
