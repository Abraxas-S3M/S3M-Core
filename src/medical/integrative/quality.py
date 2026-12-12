"""Product-quality screening for manufactured integrative products."""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

from src.medical.integrative.openfda_recalls import openfda_supplement_recall_flags
from src.medical.integrative.registry import Domain, MANUFACTURED_PRODUCT_DOMAINS


class VerificationScheme(str, Enum):
    USP = "usp"
    NSF = "nsf"
    OTHER = "other_third_party"


class ProductQuality(BaseModel):
    """Third-party verification and contamination screening metadata (synthetic fixtures)."""

    third_party_verified: bool = False
    verification_scheme: Optional[VerificationScheme] = None
    coa_present: bool = False
    heavy_metals_tested: bool = False
    adulteration_flags: List[str] = Field(default_factory=list)

    @property
    def passes_verification_gate(self) -> bool:
        if self.adulteration_flags:
            return False
        return self.third_party_verified and self.coa_present


class QualityScreenResult(str, Enum):
    PASS = "pass"
    HOLD = "hold"
    REVIEW = "review"


def screen_product_quality(
    *,
    domain: Domain,
    quality: ProductQuality,
    is_manufactured: bool = True,
    product_name: str | None = None,
) -> tuple[QualityScreenResult, List[str]]:
    """Unverified Ayurvedic/botanical manufactured products default to HOLD."""
    reasons: List[str] = []
    merged_flags = list(quality.adulteration_flags)
    if product_name:
        merged_flags.extend(openfda_supplement_recall_flags(product_name))
    if merged_flags:
        reasons.append(f"hold: adulteration flags ({', '.join(merged_flags)})")
        return QualityScreenResult.HOLD, reasons
    if domain not in MANUFACTURED_PRODUCT_DOMAINS and not is_manufactured:
        return QualityScreenResult.PASS, ["quality gate: non-manufactured route — informational only"]

    if domain in MANUFACTURED_PRODUCT_DOMAINS:
        if not quality.passes_verification_gate:
            reasons.append(
                "hold: unverified manufactured integrative product "
                "(third-party verification and COA required)"
            )
            if not quality.third_party_verified:
                reasons.append("missing: third-party verification (USP/NSF/other)")
            if not quality.coa_present:
                reasons.append("missing: certificate of analysis")
            return QualityScreenResult.HOLD, reasons
        if not quality.heavy_metals_tested:
            reasons.append("review: heavy-metals testing not documented")
            return QualityScreenResult.REVIEW, reasons

    reasons.append("pass: documented product quality checks")
    return QualityScreenResult.PASS, reasons
