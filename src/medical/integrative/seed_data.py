"""Synthetic default catalog for integrative engineering demos."""

from __future__ import annotations

from datetime import datetime, timezone

from src.medical.integrative.registry import Domain, Intervention
from src.medical.integrative.traditional import TraditionalUseRecord
from src.medical.literature.models import EvidenceSummary


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_interventions() -> list[Intervention]:
    retrieved = _ts()
    verified_botanical = Intervention(
        id="int-berberine-verified",
        domain=Domain.NUTRACEUTICAL,
        name="Berberine HCl (third-party verified)",
        ingredients=["berberine"],
        typical_use="Glycaemic support — synthetic demo only",
        evidence_summaries=[
            EvidenceSummary(
                evidence_id="ev-berberine-demo",
                route="berberine",
                outcome="HbA1c reduction",
                population="type 2 diabetes synthetic cohort",
                certainty="moderate",
                reasons=["start low: observational evidence", "upgrade: large effect"],
                pmids=["PMID:22922135"],
                retrieved_at=retrieved,
            )
        ],
        safety_refs=["dailymed:berberine-stub"],
    )
    unverified_ayurvedic = Intervention(
        id="int-ashwagandha-unverified",
        domain=Domain.AYURVEDIC,
        name="Ashwagandha root powder (unverified manufacturer)",
        ingredients=["withania somnifera"],
        typical_use="Stress support — traditional formulation",
        traditional_use_refs=["trad-ashwagandha-1"],
        evidence_summaries=[
            EvidenceSummary(
                evidence_id="ev-ashwagandha-demo",
                route="ashwagandha",
                outcome="stress scale",
                population="adults synthetic cohort",
                certainty="low",
                reasons=["start low: observational evidence"],
                pmids=["PMID:23439798"],
                retrieved_at=retrieved,
            )
        ],
        safety_refs=["openfda:ashwagandha-stub"],
    )
    nutrition = Intervention(
        id="int-mediterranean-diet",
        domain=Domain.NUTRITION,
        name="Mediterranean dietary pattern",
        ingredients=[],
        typical_use="Cardiometabolic risk reduction",
        evidence_summaries=[
            EvidenceSummary(
                evidence_id="ev-med-diet-demo",
                route="mediterranean diet",
                outcome="major cardiovascular events",
                population="high-risk synthetic cohort",
                certainty="high",
                reasons=["start high: randomized evidence"],
                pmids=["PMID:29897866"],
                retrieved_at=retrieved,
            )
        ],
        safety_refs=["nutrition:pattern-safe"],
    )
    return [verified_botanical, unverified_ayurvedic, nutrition]


def default_traditional_use() -> list[TraditionalUseRecord]:
    return [
        TraditionalUseRecord(
            record_id="trad-ashwagandha-1",
            intervention_id="int-ashwagandha-unverified",
            domain=Domain.AYURVEDIC,
            label="traditional use",
            narrative=(
                "Classical Ayurvedic literature describes Withania somnifera for rasayana "
                "and stress — recorded for cultural context only."
            ),
            source_citation="Synthetic engineering stub — not evidentiary",
        )
    ]
