"""Integrative evidence engine — unified scale, quality screen, MX-21 route inputs."""

from __future__ import annotations

from typing import Optional

from src.medical.integrative.models import (
    EvaluateInterventionRequest,
    EvaluateInterventionResponse,
    IntegrativeAssessmentsResponse,
    IntegrativeHealthResponse,
    InterventionListResponse,
)
from src.medical.integrative.registry import InterventionRegistry
from src.medical.integrative.route_inputs import to_route_inputs
from src.medical.integrative.score import assess_intervention
from src.medical.integrative.sources import IntegrativeSourceAggregator
from src.medical.integrative.store import IntegrativeStore, get_integrative_store
from src.medical.integrative.traditional import TraditionalUseRepository
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.grounding.models import GroundingContext
from src.medical.grounding.service import get_grounding_service
from src.medical.regulatory.basis import basis_for_integrative_assessment
from src.medical.workflow.principal import MedxWorkflowPrincipal


class IntegrativeService:
    def __init__(
        self,
        registry: InterventionRegistry | None = None,
        traditional: TraditionalUseRepository | None = None,
        store: IntegrativeStore | None = None,
        source_aggregator: IntegrativeSourceAggregator | None = None,
    ) -> None:
        self._registry = registry or get_intervention_registry()
        self._traditional = traditional or get_traditional_repository()
        self._store = store or get_integrative_store()
        self._sources = source_aggregator or IntegrativeSourceAggregator()

    @require_consent(category="care_coordination", purpose="integrative_evidence")
    def health(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str = "synthetic-demo",
    ) -> IntegrativeHealthResponse:
        _ = principal
        _ = patient_ref
        _ = t("integrative.health.banner", locale="en")
        append_audit("integrative", "health_check", {})
        return IntegrativeHealthResponse()

    def list_interventions(self) -> InterventionListResponse:
        return InterventionListResponse(
            intervention_ids=[i.id for i in self._registry.list_all()],
        )

    @require_consent(category="care_coordination", purpose="integrative_evidence")
    def evaluate(
        self,
        req: EvaluateInterventionRequest,
        *,
        principal: MedxWorkflowPrincipal | None = None,
        patient_ref: str | None = None,
    ) -> EvaluateInterventionResponse:
        _ = principal
        effective_patient = patient_ref or req.patient_ref
        intervention = self._registry.get(req.intervention_id)
        if intervention is None:
            raise KeyError(req.intervention_id)
        sources = None
        if req.gather_sources:
            sources = self._sources.gather(
                name=intervention.name,
                ingredients=intervention.ingredients,
            )
        trad = self._traditional.for_intervention(intervention.id)
        assessment = assess_intervention(
            intervention,
            product_quality=req.product_quality,
            sources=sources,
            traditional_records=trad,
        )
        route_inputs = to_route_inputs(
            patient_ref=effective_patient,
            interventions=[(intervention.name, intervention.id, assessment)],
        )
        self._store.save_assessment(assessment, patient_ref=effective_patient)
        append_audit(
            "integrative",
            "intervention_evaluated",
            {
                "intervention_id": intervention.id,
                "patient_ref": effective_patient,
                "quality_screen": assessment.quality_screen,
                "evidence_grade": assessment.evidence_grade,
            },
        )
        source_labels: list[str] = []
        if sources is not None:
            source_labels = list(sources.pubmed_refs) + list(sources.dsld_refs)
        grounded = None
        pack = None
        if req.gather_sources:
            question = f"What evidence supports integrative intervention {intervention.name}?"
            pack, grounded = get_grounding_service().ground_question(
                question,
                context=GroundingContext(supplements=list(intervention.ingredients)),
                domains=["supplements", "literature", "trials"],
                patient_ref=effective_patient,
            )
        basis = basis_for_integrative_assessment(
            intervention_id=intervention.id,
            evidence_grade=str(assessment.evidence_grade),
            sources=source_labels,
        )
        if pack is not None:
            basis = basis.model_copy(
                update={"sources": list(dict.fromkeys(list(basis.sources) + pack.refs))}
            )
        return EvaluateInterventionResponse(
            assessment=assessment,
            route_input_preview=route_inputs,
            basis=basis,
            grounded_answer=grounded,
        )

    def assessments_for_patient(self, patient_ref: str) -> IntegrativeAssessmentsResponse:
        return IntegrativeAssessmentsResponse(
            assessments=self._store.latest_for_patient(patient_ref),
        )


_SERVICE: Optional[IntegrativeService] = None
_REGISTRY: Optional[InterventionRegistry] = None
_TRADITIONAL: Optional[TraditionalUseRepository] = None


def get_intervention_registry() -> InterventionRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = InterventionRegistry()
        _REGISTRY.load_seed_defaults()
    return _REGISTRY


def get_traditional_repository() -> TraditionalUseRepository:
    global _TRADITIONAL
    if _TRADITIONAL is None:
        _TRADITIONAL = TraditionalUseRepository()
        _TRADITIONAL.load_seed_defaults()
    return _TRADITIONAL


def get_integrative_service() -> IntegrativeService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = IntegrativeService()
    return _SERVICE


def reset_integrative_service_for_tests() -> None:
    global _SERVICE, _REGISTRY, _TRADITIONAL
    _SERVICE = None
    _REGISTRY = None
    _TRADITIONAL = None
