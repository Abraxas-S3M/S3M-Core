"""Pharmacogenomics orchestration — PharmCAT, lab FHIR, guidelines, merge, audit."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.platform_hooks import append_audit, require_consent, schedule_notification, t
from src.medical.regulatory.basis import basis_for_pgx_recommendation
from src.medical.pgx.fhir_export import build_genomics_bundle
from src.medical.pgx.guidelines import lookup_recommendation
from src.medical.pgx.lab_observation import parse_genomics_observation
from src.medical.pgx.merge import merge_phenotypes, phenotypes_for_interactions
from src.medical.pgx.models import (
    PgxHealthResponse,
    PgxPatientProfile,
    PgxRecommendation,
)
from src.medical.pgx.pharmcat_adapter import call_pharmcat
from src.medical.pgx.store import PgxStore
from src.medical.workflow.principal import MedxWorkflowPrincipal

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_VCF = _REPO / "fixtures" / "medical" / "pgx" / "synthetic_pgx_panel.vcf"


class PgxService:
    def __init__(self, store: Optional[PgxStore] = None) -> None:
        self._store = store or PgxStore()

    @require_consent(category="genomics", purpose="treatment")
    def health(self, *, principal: MedxWorkflowPrincipal, patient_ref: str = "synthetic") -> PgxHealthResponse:
        append_audit("pgx", "health_check", {"patient_ref": patient_ref})
        _ = t("pgx.health.banner", locale="en")
        return PgxHealthResponse()

    def get_profile(self, patient_ref: str) -> PgxPatientProfile:
        profile = self._store.get_profile(patient_ref)
        if profile is None:
            return PgxPatientProfile(patient_ref=patient_ref)
        return profile

    @require_consent(category="genomics", purpose="treatment")
    def run_from_vcf(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str,
        vcf_path: Optional[str] = None,
        use_recorded_pharmcat: Optional[bool] = None,
    ) -> PgxPatientProfile:
        path = Path(vcf_path) if vcf_path else _DEFAULT_VCF
        if use_recorded_pharmcat is None:
            use_recorded_pharmcat = os.environ.get("S3M_MEDX_PGX_USE_RECORDED", "1").strip() not in (
                "0",
                "false",
                "no",
            )
        pharmcat_rows = call_pharmcat(path, use_recorded=bool(use_recorded_pharmcat))
        self._store.upsert_pharmcat_phenotypes(patient_ref, pharmcat_rows)
        return self._reconcile_profile(patient_ref, audit_event="pgx_vcf_run", extra={"vcf": str(path)})

    @require_consent(category="genomics", purpose="treatment")
    def ingest_lab_observation(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str,
        observation: Dict[str, Any],
    ) -> PgxPatientProfile:
        parsed = parse_genomics_observation(observation)
        if parsed is None:
            raise ValueError("observation_missing_gene_or_phenotype")
        self._store.upsert_lab_phenotypes(patient_ref, [parsed])
        return self._reconcile_profile(patient_ref, audit_event="pgx_lab_observation")

    def _reconcile_profile(self, patient_ref: str, *, audit_event: str, extra: Optional[Dict[str, Any]] = None) -> PgxPatientProfile:
        raw = self._store.get_profile(patient_ref) or PgxPatientProfile(patient_ref=patient_ref)
        lab = [p for p in raw.phenotypes if p.called_by.value == "lab"]
        pharm = [p for p in raw.phenotypes if p.called_by.value == "pharmcat"]
        resolved, reviews = merge_phenotypes(patient_ref=patient_ref, lab=lab, pharmcat=pharm)
        profile = PgxPatientProfile(patient_ref=patient_ref, phenotypes=resolved, review_tasks=reviews)
        self._store.save_review_tasks(patient_ref, reviews, resolved)
        for task in reviews:
            schedule_notification(
                patient_id=patient_ref,
                channel="clinician_review",
                template_key="pgx.phenotype_disagreement",
                payload={
                    "task_id": task.task_id,
                    "gene": task.gene,
                    "lab_phenotype": task.lab_phenotype,
                    "pharmcat_phenotype": task.pharmcat_phenotype,
                },
            )
        append_audit(
            "pgx",
            audit_event,
            {
                "patient_ref": patient_ref,
                "phenotype_count": len(resolved),
                "review_task_count": len(reviews),
                **(extra or {}),
            },
        )
        return profile

    @require_consent(category="genomics", purpose="treatment")
    def recommend(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str,
        gene: str,
        phenotype: str,
        drug: str,
    ) -> PgxRecommendation:
        rec = lookup_recommendation(gene, phenotype, drug)
        if rec is None:
            raise ValueError("no_guideline_match")
        append_audit(
            "pgx",
            "pgx_recommendation",
            {
                "patient_ref": patient_ref,
                "gene": gene,
                "drug": drug,
                "guideline_version": rec.guideline_version,
            },
        )
        return rec.model_copy(update={"basis": basis_for_pgx_recommendation(rec)})

    def interaction_phenotypes(self, patient_ref: str) -> Dict[str, str]:
        profile = self.get_profile(patient_ref)
        return phenotypes_for_interactions(profile.phenotypes)

    def export_fhir_bundle(
        self,
        *,
        patient_ref: str,
        drugs: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        profile = self.get_profile(patient_ref)
        recommendations: List[PgxRecommendation] = []
        for drug in drugs or []:
            for pheno in profile.phenotypes:
                rec = lookup_recommendation(pheno.gene, pheno.phenotype, drug)
                if rec is not None:
                    recommendations.append(rec)
        bundle = build_genomics_bundle(profile, recommendations)
        append_audit("pgx", "pgx_fhir_export", {"patient_ref": patient_ref, "entry_count": len(bundle.get("entry", []))})
        return bundle


def get_pgx_service() -> PgxService:
    return PgxService()
