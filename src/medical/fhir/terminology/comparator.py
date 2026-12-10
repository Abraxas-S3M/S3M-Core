"""Dry-run comparison between mapping releases on stored derived fields."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.medical.fhir.terminology.mapper import pair_comparability
from src.medical.fhir.terminology.models import DerivedFieldRepresentation, DryRunComparisonReport


def _payload_to_derived(payload: Dict[str, Any]) -> DerivedFieldRepresentation:
    from src.medical.fhir.terminology.models import MappingVerification, OriginalFieldSnapshot

    orig = payload.get("original") or {}
    ver = payload.get("verification")
    verification = None
    if isinstance(ver, dict):
        verification = MappingVerification(
            verified_by=str(ver.get("verified_by") or ""),
            verified_at=str(ver.get("verified_at") or ""),
            verification_method=str(ver.get("verification_method") or ""),
        )
    original = OriginalFieldSnapshot(
        code=orig.get("code"),
        code_namespace=orig.get("code_namespace"),
        label=orig.get("label"),
        value=orig.get("value"),
        unit=orig.get("unit"),
        method=orig.get("method"),
    )
    return DerivedFieldRepresentation(
        derived_id=str(payload["derived_id"]),
        revision_key=str(payload["revision_key"]),
        resource_type=str(payload["resource_type"]),
        patient_binding_id=str(payload["patient_binding_id"]),
        site_id=str(payload["site_id"]),
        mapping_release_id=str(payload["mapping_release_id"]),
        original=original,
        status=payload["status"],
        canonical_code=payload.get("canonical_code"),
        canonical_code_namespace=payload.get("canonical_code_namespace"),
        canonical_label=payload.get("canonical_label"),
        canonical_value=payload.get("canonical_value"),
        canonical_unit=payload.get("canonical_unit"),
        canonical_method=payload.get("canonical_method"),
        rule_id=payload.get("rule_id"),
        verification=verification,
        detail=dict(payload.get("detail") or {}),
        comparable_group_key=payload.get("comparable_group_key"),
    )


def _indexed(
    payloads: Sequence[Dict[str, Any]],
) -> Dict[Tuple[str, str], DerivedFieldRepresentation]:
    out: Dict[Tuple[str, str], DerivedFieldRepresentation] = {}
    for raw in payloads:
        d = _payload_to_derived(raw)
        out[(d.revision_key, d.patient_binding_id)] = d
    return out


def compare_derived_corpora(
    *,
    baseline_payloads: Sequence[Dict[str, Any]],
    candidate_payloads: Sequence[Dict[str, Any]],
    candidate_release_id: str,
    baseline_release_id: Optional[str],
    baseline_impacts: Optional[List[Dict[str, Any]]] = None,
    forecast_impacts: Optional[List[Dict[str, Any]]] = None,
    research_impacts: Optional[List[Dict[str, Any]]] = None,
) -> DryRunComparisonReport:
    base_idx = _indexed(baseline_payloads)
    cand_idx = _indexed(candidate_payloads)

    newly: List[Dict[str, Any]] = []
    ceased: List[Dict[str, Any]] = []
    unchanged: List[Dict[str, Any]] = []
    status_changes: List[Dict[str, Any]] = []

    keys = set(base_idx.keys()) | set(cand_idx.keys())
    for key in sorted(keys):
        left = base_idx.get(key)
        right = cand_idx.get(key)
        if left and right and left.status != right.status:
            status_changes.append(
                {
                    "revision_key": key[0],
                    "patient_binding_id": key[1],
                    "from_status": left.status,
                    "to_status": right.status,
                }
            )

    for patient in {k[1] for k in keys}:
        patient_base = [d for (rk, p), d in base_idx.items() if p == patient and d.status == "mapped"]
        patient_cand = [d for (rk, p), d in cand_idx.items() if p == patient and d.status == "mapped"]
        for a in patient_cand:
            for b in patient_base:
                if a.revision_key == b.revision_key:
                    continue
                was, _ = pair_comparability(b, a)
                now, detail = pair_comparability(a, b)
                if now == "comparable" and was != "comparable":
                    newly.append(
                        {
                            "patient_binding_id": patient,
                            "left_revision": b.revision_key,
                            "right_revision": a.revision_key,
                            "detail": detail,
                        }
                    )
                elif was == "comparable" and now != "comparable":
                    ceased.append(
                        {
                            "patient_binding_id": patient,
                            "left_revision": b.revision_key,
                            "right_revision": a.revision_key,
                            "detail": detail,
                        }
                    )
                elif was == "comparable" and now == "comparable":
                    unchanged.append(
                        {
                            "patient_binding_id": patient,
                            "left_revision": b.revision_key,
                            "right_revision": a.revision_key,
                        }
                    )

    return DryRunComparisonReport(
        candidate_release_id=candidate_release_id,
        baseline_release_id=baseline_release_id,
        newly_comparable=newly,
        ceased_comparable=ceased,
        unchanged_comparable=unchanged,
        status_changes=status_changes,
        baseline_impacts=baseline_impacts or [],
        forecast_impacts=forecast_impacts or [],
        research_impacts=research_impacts or [],
    )


def dry_run_digest(report: DryRunComparisonReport) -> str:
    raw = json.dumps(report.to_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()