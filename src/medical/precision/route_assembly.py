"""Assemble RouteInput rows from guidelines, clinician options, integrative and patient interests."""

from __future__ import annotations

from typing import Dict, List, Mapping, Sequence

from src.medical.precision.contraindications import contraindication_messages
from src.medical.precision.evidence_certainty import Certainty
from src.medical.precision.integrative_port import IntegrativeRouteCandidate, resolve_product_quality
from src.medical.precision.models import RouteCandidateSpec
from src.medical.precision.treatment_route_score import RouteInput


_CERTAINTY_MAP = {
    "HIGH": Certainty.HIGH,
    "MODERATE": Certainty.MODERATE,
    "LOW": Certainty.LOW,
    "VERY_LOW": Certainty.VERY_LOW,
}


def _certainty_from_spec(spec: RouteCandidateSpec) -> Certainty:
    key = spec.certainty.strip().upper()
    if key not in _CERTAINTY_MAP:
        raise ValueError(f"invalid certainty: {spec.certainty}")
    return _CERTAINTY_MAP[key]


def merge_candidates(
    *,
    base: Sequence[RouteCandidateSpec],
    integrative: Sequence[IntegrativeRouteCandidate],
    patient_interests: Sequence[RouteCandidateSpec],
) -> List[RouteCandidateSpec]:
    """De-duplicate by route_id; explicit clinician/guideline specs win over auto sources."""
    merged: Dict[str, RouteCandidateSpec] = {}
    for spec in list(integrative_to_specs(integrative)) + list(patient_interests) + list(base):
        merged[spec.route_id] = spec
    return list(merged.values())


def integrative_to_specs(rows: Sequence[IntegrativeRouteCandidate]) -> List[RouteCandidateSpec]:
    out: List[RouteCandidateSpec] = []
    for row in rows:
        out.append(
            RouteCandidateSpec(
                route_id=row.route_id,
                label=row.label,
                domain=row.domain,
                role=row.role,
                certainty="MODERATE",
                product_quality_verified=row.product_quality_verified,
                source="integrative",
            )
        )
    return out


def build_route_inputs(
    specs: Sequence[RouteCandidateSpec],
    *,
    patient_id: str,
    phenotypes: Mapping[str, str],
    patient_conditions: Sequence[str],
    interaction_reports: Mapping[str, object],
    integrative_candidates: Sequence[IntegrativeRouteCandidate],
    personal_fit_for_route: Mapping[str, float],
) -> List[RouteInput]:
    """Convert API specs into engine inputs with safety gates applied upstream."""
    _ = patient_id
    inputs: List[RouteInput] = []
    for spec in specs:
        certainty = _certainty_from_spec(spec)
        tokens = list(spec.route_tokens) or list(spec.interaction_items)
        ci_msgs = contraindication_messages(tokens, patient_conditions)
        pq = spec.product_quality_verified
        if pq is None:
            pq = resolve_product_quality(spec.route_id, integrative_candidates)
        fit = spec.personal_fit_override
        if fit is None:
            fit = personal_fit_for_route.get(spec.route_id, 0.7)
        interactions = interaction_reports.get(spec.route_id)
        if interactions is None:
            from src.medical.precision.interaction_graph import InteractionReport

            interactions = InteractionReport()
        inputs.append(
            RouteInput(
                route_id=spec.route_id,
                label=spec.label,
                domain=spec.domain,
                role=spec.role,
                certainty=certainty,
                traditional_use_only=spec.traditional_use_only,
                interactions=interactions,
                contraindicated=bool(ci_msgs),
                product_quality_verified=pq,
                personal_fit=float(fit),
                expected_benefit=spec.expected_benefit,
                feasibility=spec.feasibility,
                data_completeness=spec.data_completeness,
                evidence_consistency=spec.evidence_consistency,
                pending_inputs=list(spec.pending_inputs) + ([ci_msgs[0]] if ci_msgs else []),
            )
        )
    return inputs
