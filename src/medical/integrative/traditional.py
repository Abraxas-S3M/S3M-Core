"""Traditional-use documentation — displayed separately; never raises R1 certainty."""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.medical.integrative.registry import Domain


class TraditionalUseRecord(BaseModel):
    """Historical or cultural use statement without evidentiary weight."""

    record_id: str = Field(..., min_length=1, max_length=64)
    intervention_id: str = Field(..., min_length=1, max_length=128)
    domain: Domain
    label: str = Field(..., description='Always shown as "traditional use" in UI copy.')
    narrative: str = Field(..., max_length=4096)
    source_citation: str = Field(..., max_length=512)
    locale: str = Field(default="en", max_length=8)

    def display_heading(self) -> str:
        return "traditional use"


class TraditionalUseRepository:
    """Sidecar store: traditional_use must not be merged into EvidenceBody for grading."""

    def __init__(self) -> None:
        self._records: Dict[str, TraditionalUseRecord] = {}

    def put(self, record: TraditionalUseRecord) -> None:
        self._records[record.record_id] = record

    def get(self, record_id: str) -> Optional[TraditionalUseRecord]:
        return self._records.get(record_id)

    def for_intervention(self, intervention_id: str) -> List[TraditionalUseRecord]:
        return [r for r in self._records.values() if r.intervention_id == intervention_id]

    def load_seed_defaults(self) -> None:
        if self._records:
            return
        from src.medical.integrative import seed_data

        for rec in seed_data.default_traditional_use():
            self.put(rec)
