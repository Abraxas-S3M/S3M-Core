"""Impact event schema (Prompt 04) — links chart obligations to triggering audit events."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional


@dataclass(frozen=True)
class MedxImpactEvent:
    """Recorded downstream obligation shift after evidence or reconciliation changes."""

    impact_id: str
    severity: str
    summary: str
    affected_entity_type: str
    affected_entity_id: str
    caused_by_event_id: str
    obligation_labels: List[str] = field(default_factory=list)

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "MedxImpactEvent":
        return cls(
            impact_id=str(payload["impact_id"]),
            severity=str(payload.get("severity") or "informational"),
            summary=str(payload.get("summary") or ""),
            affected_entity_type=str(payload.get("affected_entity_type") or "unknown"),
            affected_entity_id=str(payload.get("affected_entity_id") or ""),
            caused_by_event_id=str(payload.get("caused_by_event_id") or ""),
            obligation_labels=list(payload.get("obligation_labels") or []),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "impact_id": self.impact_id,
            "severity": self.severity,
            "summary": self.summary,
            "affected_entity_type": self.affected_entity_type,
            "affected_entity_id": self.affected_entity_id,
            "caused_by_event_id": self.caused_by_event_id,
            "obligation_labels": list(self.obligation_labels),
        }


def impacts_for_entity(impacts: List[MedxImpactEvent], entity_type: str, entity_id: str) -> List[Dict[str, Any]]:
    return [
        i.to_dict()
        for i in impacts
        if i.affected_entity_type == entity_type and i.affected_entity_id == entity_id
    ]