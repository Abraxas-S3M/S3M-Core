"""Provider execution adapters — offline fixtures and deterministic producers only."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.admission import evaluate_model_admission
from src.medical.config import load_model_routing_config
from src.medical.handoff.arbitration_engine import arbitrate_batch
from src.medical.handoff.claim_types import StructuredClaim
from src.medical.handoff.radiology_arbitration_fixture import build_synthetic_radiology_amendment_batch
from src.medical.handoff.arbitration_service import validated_output_from_dict
from src.medical.handoff.validated_output import ValidatedSpecialistOutput
from src.medical.model_gateway.routing_models import GatewayRouteContext, ProviderExecutionResult
from src.medical.model_gateway.routing_table import provider_eval_score
from src.medical.task_router.producers import dispatch_deterministic_producer
from src.medical.task_router.registry import MedxProducerRegistry
from src.medical.task_router.snapshots import TrustedEvidenceSnapshot


@dataclass
class ProviderCostProfile:
    estimated_cost_usd: float
    estimated_latency_ms: int


class MedxModelGatewayExecutor:
    """Executes gateway providers without live external API calls."""

    def __init__(self, *, producer_registry: Optional[MedxProducerRegistry] = None) -> None:
        self._producers = producer_registry or MedxProducerRegistry()
        self._cost_overrides: Dict[str, ProviderCostProfile] = {}

    def set_cost_profile(self, provider_id: str, *, cost_usd: float, latency_ms: int) -> None:
        self._cost_overrides[provider_id] = ProviderCostProfile(
            estimated_cost_usd=cost_usd,
            estimated_latency_ms=latency_ms,
        )

    def default_cost_profile(self, provider_id: str) -> ProviderCostProfile:
        if provider_id in self._cost_overrides:
            return self._cost_overrides[provider_id]
        definition = self._provider_definition(provider_id)
        kind = str(definition.get("kind") or "")
        if kind == "internal_s3m":
            return ProviderCostProfile(estimated_cost_usd=0.12, estimated_latency_ms=4500)
        if kind == "external":
            return ProviderCostProfile(estimated_cost_usd=0.22, estimated_latency_ms=3200)
        return ProviderCostProfile(estimated_cost_usd=0.0, estimated_latency_ms=120)

    def execute(
        self,
        provider_id: str,
        *,
        context: GatewayRouteContext,
        task_id: str,
        disagreement_mode: bool = False,
    ) -> ProviderExecutionResult:
        profile = self.default_cost_profile(provider_id)
        definition = self._provider_definition(provider_id)
        kind = str(definition.get("kind") or "")
        provenance = {
            "provider_id": provider_id,
            "kind": kind,
            "task_id": task_id,
            "tenant_id": context.tenant_id,
            "data_class": context.data_class,
            "mg06_eval_score": provider_eval_score(provider_id),
        }
        if kind == "internal_s3m":
            return self._execute_internal_s3m(
                provider_id,
                definition=definition,
                profile=profile,
                provenance=provenance,
                context=context,
                disagreement_mode=disagreement_mode,
            )
        if kind == "deterministic_producer":
            return self._execute_deterministic(
                provider_id,
                definition=definition,
                profile=profile,
                provenance=provenance,
                context=context,
                task_id=task_id,
            )
        if kind == "external":
            return self._execute_external_fixture(
                provider_id,
                profile=profile,
                provenance=provenance,
                context=context,
                disagreement_mode=disagreement_mode,
            )
        return ProviderExecutionResult(
            provider_id=provider_id,
            succeeded=False,
            latency_ms=profile.estimated_latency_ms,
            cost_usd=profile.estimated_cost_usd,
            error_code="unknown_provider_kind",
            provenance=provenance,
        )

    def _provider_definition(self, provider_id: str) -> Dict[str, Any]:
        doc = load_model_routing_config()
        for row in doc.get("providers") or []:
            if isinstance(row, dict) and str(row.get("provider_id")) == provider_id:
                return row
        return {}

    def _execute_internal_s3m(
        self,
        provider_id: str,
        *,
        definition: Dict[str, Any],
        profile: ProviderCostProfile,
        provenance: Dict[str, Any],
        context: Optional[GatewayRouteContext] = None,
        disagreement_mode: bool = False,
    ) -> ProviderExecutionResult:
        engine_id = str(definition.get("engine_id") or "")
        verdict = evaluate_model_admission(engine_id)
        tenant_id = str(provenance.get("tenant_id") or "tenant-a")
        data_class = str((context.data_class if context else "") or "")
        if not verdict.inference_allowed:
            if data_class == "SYNTHETIC":
                return self._synthetic_shadow_s3m_output(
                    provider_id,
                    profile=profile,
                    provenance={
                        **provenance,
                        "admission": verdict.to_dict(),
                        "execution_mode": "synthetic_shadow_no_weights",
                    },
                    tenant_id=tenant_id,
                    disagreement_mode=disagreement_mode,
                )
            return ProviderExecutionResult(
                provider_id=provider_id,
                succeeded=False,
                latency_ms=profile.estimated_latency_ms,
                cost_usd=0.0,
                error_code="model_admission_denied",
                provenance={**provenance, "admission": verdict.to_dict()},
            )
        outputs, snapshot_keys, subjects = build_synthetic_radiology_amendment_batch(tenant_id=tenant_id)
        out_dict = outputs[0]
        out_dict["producer_id"] = provider_id
        return ProviderExecutionResult(
            provider_id=provider_id,
            succeeded=True,
            latency_ms=profile.estimated_latency_ms,
            cost_usd=profile.estimated_cost_usd,
            validated_output=out_dict,
            provenance={**provenance, "engine_id": engine_id, "snapshot_revision_keys": snapshot_keys, "task_subjects": subjects},
        )

    def _execute_deterministic(
        self,
        producer_id: str,
        *,
        definition: Dict[str, Any],
        profile: ProviderCostProfile,
        provenance: Dict[str, Any],
        context: GatewayRouteContext,
        task_id: str,
    ) -> ProviderExecutionResult:
        registration_id = str(definition.get("producer_id") or producer_id)
        registration = self._producers.get(registration_id)
        if registration is None:
            return ProviderExecutionResult(
                provider_id=producer_id,
                succeeded=False,
                latency_ms=profile.estimated_latency_ms,
                cost_usd=0.0,
                error_code="producer_not_registered",
                provenance=provenance,
            )
        snapshot = self._synthetic_snapshot(context=context, task_id=task_id)
        try:
            contract = dispatch_deterministic_producer(
                registration,
                snapshot=snapshot,
                purpose="model_gateway_route",
                task_id=task_id,
            )
        except Exception as exc:
            return ProviderExecutionResult(
                provider_id=producer_id,
                succeeded=False,
                latency_ms=profile.estimated_latency_ms,
                cost_usd=0.0,
                error_code=f"producer_dispatch_failed:{exc}",
                provenance=provenance,
            )
        validated = ValidatedSpecialistOutput(
            output_id=f"gw-out-{producer_id}-{context.request_id[:8]}",
            tenant_id=context.tenant_id,
            patient_id=context.patient_id,
            evidence_snapshot_id=context.evidence_snapshot_id or "gateway-snapshot",
            producer_id=producer_id,
            producer_version=registration.producer_version,
            structured_claims=[],
            validation_results=[],
            validation_passed=True,
            contract_dict=contract if isinstance(contract, dict) else {},
        )
        payload = validated.to_dict()
        if hasattr(contract, "to_dict"):
            payload["producer_contract"] = contract.to_dict()
        elif isinstance(contract, dict):
            payload["producer_contract"] = contract
        else:
            payload["producer_contract"] = {"bounded_task": task_id}
        return ProviderExecutionResult(
            provider_id=producer_id,
            succeeded=True,
            latency_ms=profile.estimated_latency_ms,
            cost_usd=profile.estimated_cost_usd,
            validated_output=payload,
            provenance=provenance,
        )

    def _synthetic_shadow_s3m_output(
        self,
        provider_id: str,
        *,
        profile: ProviderCostProfile,
        provenance: Dict[str, Any],
        tenant_id: str,
        disagreement_mode: bool,
    ) -> ProviderExecutionResult:
        outputs, snapshot_keys, subjects = build_synthetic_radiology_amendment_batch(tenant_id=tenant_id)
        idx = 0 if not disagreement_mode else 0
        out_dict = dict(outputs[idx])
        out_dict["producer_id"] = provider_id
        return ProviderExecutionResult(
            provider_id=provider_id,
            succeeded=True,
            latency_ms=profile.estimated_latency_ms,
            cost_usd=0.0,
            validated_output=out_dict,
            provenance={**provenance, "snapshot_revision_keys": snapshot_keys, "task_subjects": subjects},
        )

    def _synthetic_snapshot(self, *, context: GatewayRouteContext, task_id: str) -> TrustedEvidenceSnapshot:
        modalities = {
            "summarize_amended_report": frozenset({"fhir_diagnostic_report"}),
            "identify_structured_source_discrepancy": frozenset({"pet_dual_feed"}),
            "summarize_checkpoint_delta": frozenset({"review_checkpoint_pair"}),
            "review_germline_laboratory_report": frozenset({"synthetic_germline_report"}),
        }.get(task_id, frozenset({"fhir_diagnostic_report"}))
        rev_keys = tuple(context.snapshot_revision_keys) or ("tenant:medplum:demo06:aa" * 1,)
        if not context.snapshot_revision_keys:
            rev_keys = ("syn:medplum:amended-report-v2:" + "a" * 32,)
        return TrustedEvidenceSnapshot(
            snapshot_id=context.evidence_snapshot_id or "gateway-synthetic-snapshot",
            tenant_id=context.tenant_id,
            patient_id=context.patient_id,
            modalities=modalities,
            source_revision_keys=rev_keys,
            payload={"synthetic_only": True, "amended_impression": "SYNTHETIC amended impression for gateway routing."},
        )

    def _execute_external_fixture(
        self,
        provider_id: str,
        *,
        profile: ProviderCostProfile,
        provenance: Dict[str, Any],
        context: GatewayRouteContext,
        disagreement_mode: bool,
    ) -> ProviderExecutionResult:
        # Fixture external path: reuse radiology batch second producer for dual-run disagreement probes.
        outputs, snapshot_keys, subjects = build_synthetic_radiology_amendment_batch(
            tenant_id=context.tenant_id
        )
        idx = 1 if disagreement_mode or provider_id.startswith("external.") else 0
        out_dict = outputs[min(idx, len(outputs) - 1)]
        out_dict = dict(out_dict)
        out_dict["producer_id"] = provider_id
        return ProviderExecutionResult(
            provider_id=provider_id,
            succeeded=True,
            latency_ms=profile.estimated_latency_ms,
            cost_usd=profile.estimated_cost_usd,
            validated_output=out_dict,
            provenance={
                **provenance,
                "external_fixture": True,
                "snapshot_revision_keys": snapshot_keys,
                "task_subjects": subjects,
            },
        )


def outputs_to_validated(outputs: List[Dict[str, Any]]) -> List[ValidatedSpecialistOutput]:
    return [validated_output_from_dict(o) for o in outputs]


def has_substantive_disagreement(
    *,
    batch_id: str,
    outputs: List[ValidatedSpecialistOutput],
    checkpoint: str,
    snapshot_revision_keys: List[str],
    task_required_subjects: List[str],
) -> tuple[bool, List[Dict[str, Any]]]:
    claims: List[StructuredClaim] = []
    for out in outputs:
        claims.extend(out.structured_claims)
    candidates = arbitrate_batch(
        batch_id=batch_id,
        claims=claims,
        checkpoint=checkpoint,
        snapshot_revision_keys=set(snapshot_revision_keys),
        task_required_subjects=set(task_required_subjects),
    )
    disagreements = [
        c.to_dict()
        for c in candidates
        if c.relationship.value == "substantive_disagreement"
    ]
    return bool(disagreements), [c.to_dict() for c in candidates]