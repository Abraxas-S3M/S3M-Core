"""CDS Hooks response envelopes with regulatory basis (MX-37)."""

from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, Field

from src.medical.regulatory.basis import CdsBasis


class CdsHookCardsResponse(BaseModel):
    cards: List[Dict[str, Any]] = Field(default_factory=list)
    basis: CdsBasis = Field(default_factory=CdsBasis)