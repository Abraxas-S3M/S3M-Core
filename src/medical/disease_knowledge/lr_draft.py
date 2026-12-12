"""Likelihood-ratio table drafting from literature records (MX-52)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple


def lr_from_sens_spec(sensitivity: float, specificity: float) -> Tuple[float, float]:
    sens = min(max(float(sensitivity), 1e-6), 1 - 1e-6)
    spec = min(max(float(specificity), 1e-6), 1 - 1e-6)
    lr_pos = sens / (1.0 - spec)
    lr_neg = (1.0 - sens) / spec
    if lr_pos <= 0 or lr_neg <= 0:
        raise ValueError("invalid_lr_from_sens_spec")
    return lr_pos, lr_neg


def draft_row_from_extract(
    *,
    dx_id: str,
    finding: str,
    sensitivity: float,
    specificity: float,
    pretest: float,
    citations: List[str],
) -> Dict[str, Any]:
    if not citations:
        raise ValueError("citation_required_per_row")
    lr_pos, lr_neg = lr_from_sens_spec(sensitivity, specificity)
    pre = min(max(float(pretest), 1e-8), 1 - 1e-6)
    return {
        "dx_id": dx_id,
        "finding": finding,
        "pretest": pre,
        "sensitivity": round(sensitivity, 4),
        "specificity": round(specificity, 4),
        "lr": [round(lr_pos, 4), round(lr_neg, 4)],
        "citations": citations,
    }


def assemble_table(
    *,
    table_id: str,
    presentation: str,
    rows: List[Dict[str, Any]],
    pretest_default: float = 0.05,
) -> Dict[str, Any]:
    if not rows:
        raise ValueError("draft_requires_rows")
    candidates: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        dx = str(row["dx_id"])
        finding = str(row["finding"])
        citations = row.get("citations") or []
        if not citations:
            raise ValueError("citation_required_per_row")
        lr_pair = row.get("lr")
        if not lr_pair:
            lr_pair = list(lr_from_sens_spec(row["sensitivity"], row["specificity"]))
        bucket = candidates.setdefault(
            dx,
            {"dx_id": dx, "pretest": float(row.get("pretest") or pretest_default), "lr": {}, "citations": []},
        )
        bucket["lr"][finding] = lr_pair
        bucket["citations"].extend(citations)

    return {
        "table_id": table_id,
        "version": "draft",
        "status": "draft",
        "presentation": presentation,
        "approved_by": "",
        "other_mass": 0.1,
        "conditional_independence_assumption": True,
        "candidates": list(candidates.values()),
        "draft_notice": "DRAFT — clinician review required",
    }


def extract_sens_spec_from_payload(payload: Mapping[str, Any]) -> Optional[Tuple[float, float, List[str]]]:
    """Deterministic parser for synthetic PubMed fixture payloads."""
    sens = payload.get("sensitivity")
    spec = payload.get("specificity")
    citations = payload.get("citations")
    if sens is None or spec is None:
        return None
    cites = [str(c) for c in (citations or []) if c]
    if not cites:
        pmid = payload.get("pmid")
        if pmid:
            cites = [f"PMID:{pmid}"]
    if not cites:
        return None
    return float(sens), float(spec), cites
