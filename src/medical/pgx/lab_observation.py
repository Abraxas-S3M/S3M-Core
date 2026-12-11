"""Parse FHIR Genomics-style Observation resources into PGx phenotypes."""

from __future__ import annotations

from typing import Any, List, Mapping, Optional

from src.medical.pgx.models import PgxPhenotype, PgxPhenotypeSource

_GENE_EXT = "pharmacogenomic-gene"
_DIPLO_EXT = "pharmacogenomic-diplotype"


def _gene_from_observation(obs: Mapping[str, Any]) -> str:
    for ext in obs.get("extension") or []:
        if not isinstance(ext, dict):
            continue
        url = str(ext.get("url") or "")
        if _GENE_EXT not in url:
            continue
        cc = ext.get("valueCodeableConcept") or {}
        for coding in cc.get("coding") or []:
            if isinstance(coding, dict) and coding.get("code"):
                return str(coding["code"]).strip().upper()
        if cc.get("text"):
            return str(cc["text"]).strip().upper()
    code = obs.get("code") or {}
    text = str(code.get("text") or "")
    if "CYP" in text.upper():
        for token in text.replace(",", " ").split():
            if token.upper().startswith("CYP") or token.upper().startswith("SLCO"):
                return token.strip().upper()
    return ""


def _diplotype_from_observation(obs: Mapping[str, Any]) -> str:
    for ext in obs.get("extension") or []:
        if not isinstance(ext, dict):
            continue
        url = str(ext.get("url") or "")
        if _DIPLO_EXT in url and ext.get("valueString"):
            return str(ext["valueString"]).strip()
    return ""


def _phenotype_from_observation(obs: Mapping[str, Any]) -> str:
    vcc = obs.get("valueCodeableConcept") or {}
    text = str(vcc.get("text") or "").strip().lower().replace(" ", "_")
    if text:
        return text
    for coding in vcc.get("coding") or []:
        if isinstance(coding, dict) and coding.get("display"):
            return str(coding["display"]).strip().lower().replace(" ", "_")
    return ""


def _lab_name_from_observation(obs: Mapping[str, Any]) -> str:
    performers = obs.get("performer") or []
    for row in performers:
        if isinstance(row, dict) and row.get("display"):
            return str(row["display"]).strip()[:256]
    return "lab_reported"


def parse_genomics_observation(obs: Mapping[str, Any]) -> Optional[PgxPhenotype]:
    if str(obs.get("resourceType") or "") != "Observation":
        raise ValueError("FHIR resource must be Observation")
    gene = _gene_from_observation(obs)
    pheno = _phenotype_from_observation(obs)
    if not gene or not pheno:
        return None
    return PgxPhenotype(
        gene=gene,
        diplotype=_diplotype_from_observation(obs),
        phenotype=pheno,
        activity_score=None,
        source_lab=_lab_name_from_observation(obs),
        called_by=PgxPhenotypeSource.LAB,
        pharmcat_version="",
    )


def parse_genomics_observations(observations: List[Mapping[str, Any]]) -> List[PgxPhenotype]:
    out: List[PgxPhenotype] = []
    for obs in observations:
        parsed = parse_genomics_observation(obs)
        if parsed is not None:
            out.append(parsed)
    return out
