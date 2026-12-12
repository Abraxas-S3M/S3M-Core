"""Orchestration: assemble routes, score with governance weights, persist explanations, N-of-1 loop."""

from __future__ import annotations

import hashlib
import json
from typing import Dict, List, Sequence
from uuid import uuid4

from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.grounding.models import GroundingContext
from src.medical.grounding.service import get_grounding_service
from src.medical.regulatory.basis import basis_for_precision_routes
from src.medical.precision.integrative_port import IntegrativeRouteSource, StubIntegrativeRouteSource
from src.medical.precision.models import (
    OutcomeUpdateRequest,
    OutcomeUpdateResponse,
    RouteCandidateSpec,
    RouteExplanationResponse,
    RouteScoreSummary,
    ScoreRoutesRequest,
    ScoreRoutesResponse,
)
from src.medical.precision.n_of_1 import to_personal_fit, update
from src.medical.precision.outcome_store import PrecisionOutcomeStore
from src.medical.precision.route_assembly import build_route_inputs, merge_candidates
from src.medical.precision.signature_port import SignatureFitSource, StubSignatureFitSource
from src.medical.precision.store import PrecisionScoreStore
from src.medical.precision.treatment_route_score import RouteInput, rank
from src.medical.precision.weights import PrecisionWeightsRecord, load_precision_weights
from src.medical.precision.interaction_service import InteractionScreeningService
from src.medical.workflow.principal import MedxWorkflowPrincipal


class TreatmentRouteScoreService:
    def __init__(
        self,
        *,
        score_store: PrecisionScoreStore | None = None,
        outcome_store: PrecisionOutcomeStore | None = None,
        integrative: IntegrativeRouteSource | None = None,
        signature: SignatureFitSource | None = None,
        interaction_service: InteractionScreeningService | None = None,
    ) -> None:
        self._scores = score_store or PrecisionScoreStore()
        self._outcomes = outcome_store or PrecisionOutcomeStore()
        self._integrative = integrative or StubIntegrativeRouteSource()
        self._signature = signature or StubSignatureFitSource()
        self._interactions = interaction_service or InteractionScreeningService()

    def personal_fit_for_route(self, patient_id: str, route_id: str, *, base: float = 0.7) -> float:
        learned = self._outcomes.get_fit(patient_id, route_id)
        if learned is not None:
            return learned
        sig = self._signature.personal_fit(patient_id, route_id)
        return float(sig if sig is not None else base)

    def _inputs_hash(
        self,
        specs: Sequence[RouteCandidateSpec],
        phenotypes: Dict[str, str],
        weights_version: str,
    ) -> str:
        payload = {
            "candidates": [s.model_dump(mode="json") for s in specs],
            "phenotypes": dict(sorted(phenotypes.items())),
            "weights_version": weights_version,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def _patient_interest_candidates(self, patient_id: str) -> List[RouteCandidateSpec]:
        # MX-09 patient-stated interests — stub until wired to patient_inputs store.
        _ = patient_id
        return []

    @require_consent(category="care_coordination", purpose="precision_treatment_scoring")
    def score_routes(
        self,
        *,
        patient_id: str,
        req: ScoreRoutesRequest,
        principal: MedxWorkflowPrincipal | None = None,
        consent_tenant_id: str = "synthetic-tenant-a",
    ) -> ScoreRoutesResponse:
        _ = principal, consent_tenant_id
        _ = t("precision.score.banner", locale="en")
        weights_rec = load_precision_weights(tenant_id=req.tenant_id)
        integrative_rows = self._integrative.list_candidates(patient_id) if req.include_integrative else []
        interest_rows = self._patient_interest_candidates(patient_id) if req.include_patient_interests else []
        specs = merge_candidates(base=req.candidates, integrative=integrative_rows, patient_interests=interest_rows)

        fit_map = {
            s.route_id: self.personal_fit_for_route(
                patient_id,
                s.route_id,
                base=s.personal_fit_override if s.personal_fit_override is not None else 0.7,
            )
            for s in specs
        }
        interaction_reports: Dict[str, object] = {}
        for spec in specs:
            if spec.interaction_items:
                interaction_reports[spec.route_id] = self._interactions.screen(
                    spec.interaction_items,
                    req.phenotypes,
                    audit_patient_ref=patient_id,
                )
        route_inputs = build_route_inputs(
            specs,
            patient_id=patient_id,
            phenotypes=req.phenotypes,
            patient_conditions=req.patient_conditions,
            interaction_reports=interaction_reports,
            integrative_candidates=integrative_rows,
            personal_fit_for_route=fit_map,
        )
        inputs_hash = self._inputs_hash(specs, req.phenotypes, weights_rec.version)
        ranked_scores = rank(route_inputs, weights_rec.weights)

        summaries: List[RouteScoreSummary] = []
        for inp, scored in zip(route_inputs, ranked_scores):
            score_id = f"prs-{uuid4().hex[:12]}"
            explanation = self._to_explanation(
                score_id=score_id,
                patient_id=patient_id,
                inp=inp,
                scored=scored,
                weights_rec=weights_rec,
                inputs_hash=inputs_hash,
            )
            self._scores.save(explanation)
            summaries.append(
                RouteScoreSummary(
                    score_id=score_id,
                    route_id=scored.route_id,
                    label=scored.label,
                    status=scored.status,
                    score=scored.score,
                    ci_low=scored.ci[0] if scored.ci else None,
                    ci_high=scored.ci[1] if scored.ci else None,
                    role=scored.role,
                    ceiling=scored.ceiling,
                    capped=scored.capped,
                    dimensions=dict(scored.dimensions),
                    weights_version=weights_rec.version,
                    inputs_hash=inputs_hash,
                )
            )

        append_audit(
            "precision",
            "routes_scored",
            {
                "patient_id": patient_id,
                "route_count": len(summaries),
                "weights_version": weights_rec.version,
                "inputs_hash": inputs_hash,
            },
        )
        basis = basis_for_precision_routes(
            weights_version=weights_rec.version,
            inputs_hash=inputs_hash,
        )
        return ScoreRoutesResponse(patient_id=patient_id, ranked=summaries, basis=basis)

    def _to_explanation(
        self,
        *,
        score_id: str,
        patient_id: str,
        inp: RouteInput,
        scored: object,
        weights_rec: PrecisionWeightsRecord,
        inputs_hash: str,
    ) -> RouteExplanationResponse:
        s = scored
        question = f"What evidence supports the treatment route {inp.label}?"
        med_list = [inp.label] if inp.domain == "pharmaceutical" else []
        supp_list = [inp.label] if inp.domain != "pharmaceutical" else []
        domains = ["literature", "drugs", "trials"]
        if supp_list:
            domains.append("supplements")
        pack, grounded = get_grounding_service().ground_question(
            question,
            context=GroundingContext(medications=med_list, supplements=supp_list),
            domains=domains,
            patient_ref=patient_id,
        )
        basis = basis_for_precision_routes(
            weights_version=weights_rec.version,
            inputs_hash=inputs_hash,
        )
        merged_sources = list(dict.fromkeys(list(basis.sources) + pack.refs))
        basis = basis.model_copy(update={"sources": merged_sources})
        return RouteExplanationResponse(
            score_id=score_id,
            patient_id=patient_id,
            route_id=s.route_id,
            label=s.label,
            status=s.status,
            score=s.score,
            role=s.role,
            ceiling=s.ceiling,
            capped=s.capped,
            dimensions=dict(s.dimensions),
            reasons=list(s.reasons),
            would_change=list(s.would_change),
            weights_version=weights_rec.version,
            weights_approver=weights_rec.approver,
            weights_effective_date=weights_rec.effective_date,
            inputs_hash=inputs_hash,
            basis=basis,
            grounded_answer=grounded,
        )

    def get_explanation(self, patient_id: str, score_id: str) -> RouteExplanationResponse:
        record = self._scores.get(score_id)
        if record is None or record.patient_id != patient_id:
            raise KeyError(score_id)
        return record

    @require_consent(category="care_coordination", purpose="precision_outcome_learning")
    def update_outcome(
        self,
        *,
        patient_id: str,
        req: OutcomeUpdateRequest,
        principal: MedxWorkflowPrincipal | None = None,
        consent_tenant_id: str = "synthetic-tenant-a",
    ) -> OutcomeUpdateResponse:
        _ = principal, consent_tenant_id
        est = update(
            req.prior_mean,
            req.prior_sd,
            req.before,
            req.after,
            req.measurement_sd,
            lower_is_better=req.lower_is_better,
        )
        fit = to_personal_fit(est)
        self._outcomes.save_fit(
            patient_id,
            req.route_id,
            personal_fit=fit,
            prob_benefit=est.prob_benefit,
            n_pairs=est.n_pairs,
        )
        append_audit(
            "precision",
            "n_of_1_updated",
            {"patient_id": patient_id, "route_id": req.route_id, "personal_fit": fit},
        )
        return OutcomeUpdateResponse(
            route_id=req.route_id,
            personal_fit=fit,
            prob_benefit=est.prob_benefit,
            n_pairs=est.n_pairs,
        )

    @staticmethod
    def research_plane_population_prior_note() -> str:
        """Federated aggregates may inform research priors only — never auto-write to care scoring."""
        return (
            "Population priors from federated_research remain on the research plane; "
            "they are not merged into bedside route scores without human-approved governance."
        )


_service: TreatmentRouteScoreService | None = None


def get_treatment_route_score_service() -> TreatmentRouteScoreService:
    global _service
    if _service is None:
        _service = TreatmentRouteScoreService()
    return _service
