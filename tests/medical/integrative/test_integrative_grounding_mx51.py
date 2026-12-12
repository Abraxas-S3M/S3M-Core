"""Integrative evaluations attach grounded evidence (MX-51)."""

from __future__ import annotations

from src.medical.integrative.models import EvaluateInterventionRequest
from src.medical.integrative.service import IntegrativeService


def test_integrative_evaluate_attaches_grounded_answer(
    integrative_service: IntegrativeService,
    integrative_principal,
) -> None:
    resp = integrative_service.evaluate(
        EvaluateInterventionRequest(intervention_id="int-berberine-verified", gather_sources=True),
        principal=integrative_principal,
        patient_ref="synthetic-demo",
    )
    assert resp.grounded_answer is not None
    assert resp.basis.sources
