"""Integrative knowledge facts with tier and provenance — traditional use never implies clinical proof."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, Field


class SourceTier(str, Enum):
    """MX-47-aligned evidence tiers (T1 strongest regulatory, T5 cultural/traditional only)."""

    T1 = "T1"  # regulatory opinion (EMA HMPC)
    T2 = "T2"  # authoritative reference monographs (ODS, NCCIH)
    T3 = "T3"  # peer-reviewed literature indexes
    T4 = "T4"  # chemistry / mechanism plausibility
    T5 = "T5"  # ethnobotanical / traditional use — not clinical evidence


TRADITIONAL_USE_LABEL = "traditional use — not clinical evidence"
MECHANISM_PLAUSIBILITY_LABEL = "mechanism plausibility — not a confirmed interaction"


class Provenance(BaseModel):
    source_id: str
    record_id: str
    url: str
    retrieved_at: str
    source_version: str
    licence: str
    content_sha256: str
    commercial_use: str = "unknown"
    attribution: str = ""


class EmaHerbalStatus(BaseModel):
    """EMA HMPC monograph disposition for a botanical ingredient."""

    botanical_name: str
    monograph_id: str
    status: str = Field(
        description="well_established_use | traditional_use | other",
    )
    summary: str = Field(max_length=2048)
    url: str
    provenance: Provenance


class IntegrativeKnowledgeFact(BaseModel):
    """One attributable row in the integrative knowledge store."""

    fact_id: str
    source_id: str
    tier: SourceTier
    botanical_names: List[str] = Field(default_factory=list)
    ingredient: str = ""
    title: str
    body: str = Field(max_length=8192)
    provenance: Provenance
    tags: List[str] = Field(default_factory=list)
    payload: Dict[str, Any] = Field(default_factory=dict)

    @property
    def is_traditional_use(self) -> bool:
        return self.tier == SourceTier.T5
