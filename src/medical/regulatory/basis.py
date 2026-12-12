"""Shared CDS basis contract — lets clinicians review recommendation provenance (FDA CDS criterion 4)."""

from __future__ import annotations

from typing import List, Sequence

from pydantic import BaseModel, Field


class CdsBasis(BaseModel):
    """Minimum review packet for non-device CDS responses; not a legal classification."""

    inputs_used: List[str] = Field(default_factory=list)
    sources: List[str] = Field(default_factory=list)
    logic_version: str = Field(default="", max_length=256)
    limitations: List[str] = Field(default_factory=list)
    uncertainty: str = Field(default="", max_length=1024)


def basis_minimal(
    *,
    inputs_used: Sequence[str] | None = None,
    sources: Sequence[str] | None = None,
    logic_version: str = "",
    limitations: Sequence[str] | None = None,
    uncertainty: str = "",
) -> CdsBasis:
    return CdsBasis(
        inputs_used=list(inputs_used or []),
        sources=list(sources or []),
        logic_version=logic_version,
        limitations=list(limitations or []),
        uncertainty=uncertainty,
    )


def basis_for_precision_routes(*, weights_version: str, inputs_hash: str) -> CdsBasis:
    return basis_minimal(
        inputs_used=[f"weights_version={weights_version}", f"inputs_hash={inputs_hash}"],
        logic_version=weights_version,
        limitations=[
            "Ranked scores are drafts; governance weights and safety gates may cap routes.",
        ],
        uncertainty="Synthetic demo scoring — not validated for clinical use.",
    )


def basis_for_differential(*, table_id: str, table_version: str, digest: str) -> CdsBasis:
    return basis_minimal(
        inputs_used=[f"differential_table={table_id}", f"table_version={table_version}"],
        sources=[f"numeric_digest:{digest}"],
        logic_version=table_version,
        limitations=[
            "Numeric differential is fixed at assembly; narrative draft is optional and separate.",
            decision_support_label(),
        ],
        uncertainty="Conditional independence and table priors are synthetic engineering assumptions.",
    )


def decision_support_label() -> str:
    return "Decision support, not a diagnosis"


def basis_for_interaction_screen(findings_sources: Sequence[str]) -> CdsBasis:
    return basis_minimal(
        inputs_used=["medication_and_phenotype_list"],
        sources=list(dict.fromkeys(findings_sources)),
        logic_version="medx_interaction_graph.v1",
        limitations=["Screening does not replace pharmacist or physician judgment."],
        uncertainty="Coverage depends on loaded interaction and PGx knowledge snapshots.",
    )


def basis_for_pgx_recommendation(rec: object) -> CdsBasis:
    citation = str(getattr(rec, "citation", "") or "")
    guideline = str(getattr(rec, "guideline_version", "") or "")
    ks_ver = str(getattr(rec, "knowledge_source_version", "") or "")
    return basis_minimal(
        inputs_used=[
            f"gene={getattr(rec, 'gene', '')}",
            f"phenotype={getattr(rec, 'phenotype', '')}",
            f"drug={getattr(rec, 'drug', '')}",
        ],
        sources=[s for s in (citation, guideline, ks_ver) if s],
        logic_version=guideline or "cpic_fixture",
        limitations=["Guideline text is summarized; verify against source guideline."],
        uncertainty="Synthetic genotypes only in public repository fixtures.",
    )


def basis_for_literature_query(
    *,
    retrieval_refs: Sequence[str],
    answer_citations: Sequence[str],
    extraction_method: str = "rules",
) -> CdsBasis:
    return basis_minimal(
        inputs_used=["synthetic_phs"],
        sources=list(dict.fromkeys(list(retrieval_refs) + list(answer_citations))),
        logic_version=extraction_method,
        limitations=[
            "Answers are citation-checked drafts; may omit contraindications present only in full text.",
        ],
        uncertainty="Retrieval is bounded to configured knowledge connectors.",
    )


def basis_for_grounded_answer(
    *,
    question: str,
    evidence_refs: Sequence[str],
    extraction_method: str,
    claims: Sequence[object],
) -> CdsBasis:
    claim_count = len(claims)
    return basis_minimal(
        inputs_used=[f"question_chars={len(question.strip())}"],
        sources=list(dict.fromkeys(evidence_refs)),
        logic_version=f"medx.grounding.{extraction_method}",
        limitations=[
            "Grounded claims are drafts; verify against source records before clinical action.",
            decision_support_label(),
        ],
        uncertainty=f"{claim_count} citation-checked claim(s); abstains when evidence pack is empty or weak.",
    )


def basis_for_integrative_assessment(*, intervention_id: str, evidence_grade: str, sources: Sequence[str]) -> CdsBasis:
    return basis_minimal(
        inputs_used=[f"intervention_id={intervention_id}"],
        sources=list(sources),
        logic_version="integrative_scale.v1",
        limitations=[
            "Traditional-use and quality screens cap certainty; product quality must be verified clinically.",
        ],
        uncertainty=f"Evidence grade={evidence_grade} on synthetic connector fixtures.",
    )


def basis_for_cds_hook(*, hook: str, card_count: int) -> CdsBasis:
    return basis_minimal(
        inputs_used=[f"cds_hook={hook}"],
        sources=["src/medical/smart_interop/cds_service.py"],
        logic_version="cds_hooks.v1",
        limitations=[
            "Cards are draft suggestions; EHR must not auto-accept without clinician action.",
        ],
        uncertainty=f"{card_count} card(s) synthesized for hook {hook}.",
    )
