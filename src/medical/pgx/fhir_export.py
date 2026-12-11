"""FHIR Genomics Reporting IG-style export for synthetic PGx phenotypes and recommendations."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from src.medical.pgx.models import PgxPatientProfile, PgxRecommendation

_GENE_EXT = "http://hl7.org/fhir/uv/genomics-reporting/StructureDefinition/pharmacogenomic-gene"
_DIPLO_EXT = "http://hl7.org/fhir/uv/genomics-reporting/StructureDefinition/pharmacogenomic-diplotype"
_DRAFT = "DRAFT — clinician review required"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def phenotype_observation(pheno: Any, *, patient_ref: str) -> Dict[str, Any]:
    return {
        "resourceType": "Observation",
        "id": f"pgx-{pheno.gene.lower()}",
        "status": "preliminary",
        "category": [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                        "code": "laboratory",
                    }
                ]
            }
        ],
        "code": {
            "coding": [{"system": "http://loinc.org", "code": "81227-4", "display": "Pharmacogenomic study"}],
            "text": f"{pheno.gene} pharmacogene result",
        },
        "subject": {"reference": f"Patient/{patient_ref}"},
        "effectiveDateTime": _now_iso(),
        "valueCodeableConcept": {"text": pheno.phenotype},
        "extension": [
            {
                "url": _GENE_EXT,
                "valueCodeableConcept": {
                    "coding": [{"system": "https://www.genenames.org", "code": pheno.gene}],
                    "text": pheno.gene,
                },
            },
            {
                "url": _DIPLO_EXT,
                "valueString": pheno.diplotype,
            },
        ],
        "note": [{"text": _DRAFT}],
        "method": {
            "text": pheno.called_by.value,
        },
    }


def recommendation_observation(rec: PgxRecommendation, *, patient_ref: str) -> Dict[str, Any]:
    return {
        "resourceType": "Observation",
        "id": f"pgx-rec-{rec.gene.lower()}-{rec.drug}",
        "status": "preliminary",
        "code": {
            "text": f"CPIC recommendation {rec.gene} / {rec.drug}",
        },
        "subject": {"reference": f"Patient/{patient_ref}"},
        "effectiveDateTime": _now_iso(),
        "valueString": rec.recommendation_text,
        "component": [
            {"code": {"text": "strength"}, "valueString": rec.strength},
            {"code": {"text": "guidelineVersion"}, "valueString": rec.guideline_version},
            {"code": {"text": "citation"}, "valueString": rec.citation},
        ],
        "note": [{"text": _DRAFT}],
    }


def genomics_diagnostic_report(
    profile: PgxPatientProfile,
    recommendations: List[PgxRecommendation],
) -> Dict[str, Any]:
    obs_refs = [
        {"reference": f"Observation/pgx-{p.gene.lower()}"} for p in profile.phenotypes
    ]
    for rec in recommendations:
        obs_refs.append({"reference": f"Observation/pgx-rec-{rec.gene.lower()}-{rec.drug}"})

    return {
        "resourceType": "DiagnosticReport",
        "id": f"pgx-report-{profile.patient_ref}",
        "status": "partial",
        "category": [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                        "code": "GE",
                        "display": "Genetics",
                    }
                ]
            }
        ],
        "code": {
            "coding": [{"system": "http://loinc.org", "code": "81247-9", "display": "Master HL7 genetic reporting panel"}],
            "text": "Pharmacogenomics genomics report",
        },
        "subject": {"reference": f"Patient/{profile.patient_ref}"},
        "effectiveDateTime": _now_iso(),
        "result": obs_refs,
        "conclusion": _DRAFT,
    }


def build_genomics_bundle(
    profile: PgxPatientProfile,
    recommendations: List[PgxRecommendation],
) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    for pheno in profile.phenotypes:
        resource = phenotype_observation(pheno, patient_ref=profile.patient_ref)
        entries.append({"resource": resource})
    for rec in recommendations:
        entries.append({"resource": recommendation_observation(rec, patient_ref=profile.patient_ref)})
    entries.append({"resource": genomics_diagnostic_report(profile, recommendations)})
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "timestamp": _now_iso(),
        "entry": entries,
    }
