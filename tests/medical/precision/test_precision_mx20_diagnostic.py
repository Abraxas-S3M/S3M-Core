"""MX-20 — differential profile, provenance, and narrative isolation from R4 numerics."""

from __future__ import annotations

import copy
import math

from src.medical.precision.diagnostic_service import PersonalizedDiagnosticService
from src.medical.precision.dx_lr_loader import load_lr_table, table_other_mass
from src.medical.precision.models import SourceFactRef


def _fact(fid: str) -> list[SourceFactRef]:
    return [
        SourceFactRef(
            fact_id=fid,
            domain="synthetic",
            resource_type="Observation",
            detail="test fixture",
        )
    ]


def test_remainder_meets_configured_minimum(precision_consent) -> None:
    table = load_lr_table("synthetic_respiratory_v1")
    other_mass = table_other_mass(table)
    svc = PersonalizedDiagnosticService()
    profile = svc.build_profile(
        principal=_open_principal(),
        patient_id="patient-synthetic",
        table_id="synthetic_respiratory_v1",
        findings={"fever": True, "crackles": True},
        finding_provenance={"fever": _fact("f1"), "crackles": _fact("f2")},
    )
    remainder = [r for r in profile.numeric.differential if r.dx_id == "other_or_not_listed"][0]
    assert remainder.probability >= other_mass - 1e-9
    assert math.isclose(sum(r.probability for r in profile.numeric.differential), 1.0, rel_tol=1e-9)


def test_narrative_cannot_change_numeric_results(monkeypatch, precision_consent) -> None:
    monkeypatch.setenv("S3M_MEDX_INFERENCE_ENABLED", "true")
    svc = PersonalizedDiagnosticService()
    base = svc.build_profile(
        principal=_open_principal(),
        patient_id="patient-synthetic",
        table_id="synthetic_respiratory_v1",
        findings={"fever": True},
        finding_provenance={"fever": _fact("fever-obs-1")},
        request_narrative=False,
    )
    numeric_before = copy.deepcopy(base.numeric.model_dump())

    monkeypatch.setattr(
        "src.medical.precision.diagnostic_service._gateway_narrative",
        lambda **kwargs: "ALTERED PROBABILITIES pneumonia 99%",
    )
    with_narrative = svc.build_profile(
        principal=_open_principal(),
        patient_id="patient-synthetic",
        table_id="synthetic_respiratory_v1",
        findings={"fever": True},
        finding_provenance={"fever": _fact("fever-obs-1")},
        request_narrative=True,
    )
    assert with_narrative.numeric.model_dump() == numeric_before
    assert with_narrative.narrative_draft


def test_every_finding_traces_to_source_fact(precision_consent) -> None:
    svc = PersonalizedDiagnosticService()
    profile = svc.build_profile(
        principal=_open_principal(),
        patient_id="patient-synthetic",
        table_id="synthetic_respiratory_v1",
        findings={"fever": True, "wheeze": False},
        finding_provenance={"fever": _fact("rpm:fever"), "wheeze": _fact("exam:wheeze")},
    )
    for row in profile.finding_provenance:
        assert row.source_facts
        assert row.source_facts[0].fact_id


def _open_principal():
    from src.medical.workflow.capabilities import MedxCapability
    from src.medical.workflow.principal import principal_from_mapping

    principal = principal_from_mapping(
        "care-team-test",
        {
            "tenant_id": "synthetic-tenant-a",
            "capabilities": [MedxCapability.READ.value],
            "patient_grants": ["*"],
            "source_grants": ["*"],
        },
        auth_source="test",
    )
    assert principal is not None
    return principal
