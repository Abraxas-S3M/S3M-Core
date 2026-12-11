"""Intervention registry — one catalog across integrative and conventional domains."""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

from src.medical.literature.models import EvidenceSummary, DRAFT_NOTICE


class Domain(str, Enum):
    """Therapeutic modality; evidence is graded on a single R1 scale per domain."""

    PHARMACEUTICAL = "pharmaceutical"
    NUTRITION = "nutrition"
    NUTRACEUTICAL = "nutraceutical"
    BOTANICAL = "botanical"
    AYURVEDIC = "ayurvedic"
    FUNCTIONAL = "functional"
    MIND_BODY = "mind_body"


MANUFACTURED_PRODUCT_DOMAINS = frozenset({Domain.BOTANICAL, Domain.AYURVEDIC, Domain.NUTRACEUTICAL})


class Intervention(BaseModel):
    """A route-under-evaluation with ingredients, evidence bodies, and safety pointers."""

    id: str = Field(..., min_length=1, max_length=128)
    domain: Domain
    name: str = Field(..., min_length=1, max_length=256)
    ingredients: List[str] = Field(default_factory=list)
    preparation: Optional[str] = Field(default=None, max_length=512)
    typical_use: Optional[str] = Field(default=None, max_length=512)
    traditional_use_refs: List[str] = Field(
        default_factory=list,
        description="Refs to traditional-use records only — never evidence certainty.",
    )
    evidence_summaries: List[EvidenceSummary] = Field(default_factory=list)
    safety_refs: List[str] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)

    @property
    def is_manufactured_product(self) -> bool:
        """True when sold as a finished product (quality screening applies)."""
        return self.domain in MANUFACTURED_PRODUCT_DOMAINS


class InterventionRegistry:
    """In-memory registry with optional persistence via IntegrativeStore."""

    def __init__(self) -> None:
        self._by_id: dict[str, Intervention] = {}

    def register(self, intervention: Intervention) -> None:
        if not intervention.id:
            raise ValueError("intervention id required")
        self._by_id[intervention.id] = intervention

    def get(self, intervention_id: str) -> Optional[Intervention]:
        return self._by_id.get(intervention_id)

    def list_all(self) -> List[Intervention]:
        return list(self._by_id.values())

    def load_seed_defaults(self) -> None:
        """Synthetic demo catalog for engineering tests (no PHI)."""
        if self._by_id:
            return
        from src.medical.integrative import seed_data

        for item in seed_data.default_interventions():
            self.register(item)
