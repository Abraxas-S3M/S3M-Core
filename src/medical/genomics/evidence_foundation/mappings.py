"""Verified variant mappings — Prompt 22 gate before patient impact."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from src.medical.genomics.evidence_foundation.models import VerifiedVariantMapping

_DEFAULT_MAPPINGS = (
    Path(__file__).resolve().parents[4] / "configs" / "medical" / "genomics_verified_mappings_v1.yaml"
)


def registry_bytes_sha256(path: Optional[Path] = None) -> str:
    p = path or _DEFAULT_MAPPINGS
    return hashlib.sha256(p.read_bytes()).hexdigest()


@lru_cache(maxsize=4)
def load_verified_mappings(path_str: Optional[str] = None) -> tuple[VerifiedVariantMapping, ...]:
    p = Path(path_str) if path_str else _DEFAULT_MAPPINGS
    with open(p, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ValueError("verified mappings fixture must be a mapping")
    rows: List[VerifiedVariantMapping] = []
    for item in raw.get("mappings") or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            VerifiedVariantMapping(
                variant_key=str(item["variant_key"]),
                gene_symbol=str(item.get("gene_symbol") or ""),
                patient_id=item.get("patient_id"),
                lab_finding_id=item.get("lab_finding_id"),
                lab_report_record_id=item.get("lab_report_record_id"),
                mapping_verified_by=item.get("mapping_verified_by"),
                mapping_verified_at=item.get("mapping_verified_at"),
                requires_manual_mapping=bool(item.get("requires_manual_mapping", False)),
            )
        )
    return tuple(rows)


def mapping_index(path_str: Optional[str] = None) -> Dict[str, VerifiedVariantMapping]:
    return {m.variant_key: m for m in load_verified_mappings(path_str)}


def resolved_patient_mapping(variant_key: str, path_str: Optional[str] = None) -> Optional[VerifiedVariantMapping]:
    row = mapping_index(path_str).get(variant_key)
    if row is None:
        return None
    if row.requires_manual_mapping or not row.patient_id or not row.lab_finding_id:
        return None
    return row