"""Merge lab-reported and PharmCAT phenotypes with precedence and review tasks."""

from __future__ import annotations

from typing import Dict, List, Tuple
from uuid import uuid4

from src.medical.pgx.models import PgxPhenotype, PgxReviewTask


def _index_by_gene(rows: List[PgxPhenotype]) -> Dict[str, PgxPhenotype]:
    out: Dict[str, PgxPhenotype] = {}
    for row in rows:
        out[row.gene] = row
    return out


def merge_phenotypes(
    *,
    patient_ref: str,
    lab: List[PgxPhenotype],
    pharmcat: List[PgxPhenotype],
) -> Tuple[List[PgxPhenotype], List[PgxReviewTask]]:
    """
    Lab phenotypes take precedence; PharmCAT fills gaps.

    When both sources disagree on phenotype for a gene, emit a review task and keep the lab value.
    """
    lab_by_gene = _index_by_gene(lab)
    pharm_by_gene = _index_by_gene(pharmcat)
    genes = sorted(set(lab_by_gene) | set(pharm_by_gene))
    resolved: List[PgxPhenotype] = []
    reviews: List[PgxReviewTask] = []

    for gene in genes:
        lab_row = lab_by_gene.get(gene)
        pharm_row = pharm_by_gene.get(gene)
        if lab_row and pharm_row:
            if _normalize_pheno(lab_row.phenotype) != _normalize_pheno(pharm_row.phenotype):
                reviews.append(
                    PgxReviewTask(
                        task_id=f"pgx-review-{uuid4().hex[:12]}",
                        patient_ref=patient_ref,
                        gene=gene,
                        lab_phenotype=lab_row.phenotype,
                        pharmcat_phenotype=pharm_row.phenotype,
                    )
                )
            resolved.append(lab_row)
        elif lab_row:
            resolved.append(lab_row)
        elif pharm_row:
            resolved.append(pharm_row)
    return resolved, reviews


def _normalize_pheno(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def phenotypes_for_interactions(phenotypes: List[PgxPhenotype]) -> Dict[str, str]:
    """Feed MX-16 R2 screen: gene -> phenotype label."""
    return {p.gene: p.phenotype for p in phenotypes}
