"""Integration ports for upstream MEDX modules (MX-14 / MX-17) — fail-soft when not merged."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from src.medical.precision.models import SourceFactRef

_MX14_MODULE = "src.medical.med_rec"
_MX17_MODULE = "src.medical.pgx"


def med_rec_medication_facts(patient_id: str) -> Tuple[List[Dict[str, Any]], List[SourceFactRef], List[str]]:
    """
    Medication reconciliation list from MX-14 when present.
    Returns (rows, fact_refs, integration_gaps).
    """
    try:
        __import__(_MX14_MODULE, fromlist=["get_med_rec_service"])
    except ImportError:
        gap = "MX-14 med_rec module not merged; medication list unavailable"
        ref = SourceFactRef(
            fact_id="integration:med_rec:pending",
            domain="med_rec",
            resource_type="IntegrationPort",
            detail=gap,
        )
        return [], [ref], [gap]
    # Future MX-14 wire-up: replace stub without changing signature assembly contract.
    gap = "MX-14 med_rec present but precision wire-up pending"
    ref = SourceFactRef(
        fact_id=f"integration:med_rec:patient:{patient_id}",
        domain="med_rec",
        resource_type="IntegrationPort",
        detail=gap,
    )
    return [], [ref], [gap]


def pgx_profile_facts(patient_id: str) -> Tuple[List[Dict[str, Any]], List[SourceFactRef], List[str]]:
    """Pharmacogenomic profile from MX-17 when present."""
    try:
        __import__(_MX17_MODULE, fromlist=["get_pgx_service"])
    except ImportError:
        gap = "MX-17 pgx module not merged; PGx profile unavailable"
        ref = SourceFactRef(
            fact_id="integration:pgx:pending",
            domain="pgx",
            resource_type="IntegrationPort",
            detail=gap,
        )
        return [], [ref], [gap]
    gap = "MX-17 pgx present but precision wire-up pending"
    ref = SourceFactRef(
        fact_id=f"integration:pgx:patient:{patient_id}",
        domain="pgx",
        resource_type="IntegrationPort",
        detail=gap,
    )
    return [], [ref], [gap]
