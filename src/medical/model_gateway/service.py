"""MEDX model gateway — routing, fallback, dual-run arbitration, and audit persistence."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.handoff.arbitration_service import (
    EvidenceArbitrationService,
    get_evidence_arbitration_service,
)
from src.medical.handoff.claim_types import ClaimRelationship
from src.medical.model_gateway.executor import (
    MedxModelGatewayExecutor,
    has_substantive_disagreement,
    outputs_to_validated,
)
from src.medical.model_gateway.routing_models import (
    GatewayRequestStatus,
    GatewayRouteContext,
    RoutingStrategy,
    routing_policy_version,
)
from src.medical.model_gateway.provider_registry import get_model_provider_registry
from src.medical.model_gateway.routing_table import (
    load_task_routing_spec,
    provider_eval_score,
    tenant_external_opted_in,
)
from src.medical.persistence.store import MedxPersistenceStore, get_medx_store
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class MedxModelGatewayService:
    def __init__(
        self,
        *,
        store: Optional[MedxPersistenceStore] = None,
        executor: Optional[MedxModelGatewayExecutor] = None,
        arbitration: Optional[EvidenceArbitrationService] = None,
    ) -> None:
        self._store = store or get_medx_store()
        self._executor = executor or MedxModelGatewayExecutor()
        self._arbitration = arbitration or get_evidence_arbitration_service()
        self._registry = get_model_provider_registry()

    def resolve_eligible_candidates(
        self,
        *,
        tenant_id: str,
        task_id: str,
        data_class: str,
    ) -> Dict[str, Any]:
        spec = load_task_routing_spec(task_id)
        if spec is None:
            return {"task_id": task_id, "eligible": [], "excluded": [{"reason": "unknown_task"}]}
        eligible: List[Dict[str, Any]] = []
        excluded: List[Dict[str, Any]] = []
        external_ok = tenant_external_opted_in(tenant_id)
        for candidate in spec.candidates:
            definition = self._provider_definition(candidate.provider_id)
            reasons: List[str] = []
            if not definition:
                reasons.append("unknown_provider")
            else:
                if bool(definition.get("external")) and not external_ok:
                    reasons.append("tenant_external_not_opted_in")
                data_classes = {str(x) for x in (definition.get("data_classes") or [])}
                if data_class not in data_classes:
                    reasons.append("data_class_not_supported")
                if data_class not in candidate.constraints.required_data_class_support:
                    reasons.append("candidate_constraint_data_class")
                score = provider_eval_score(candidate.provider_id)
                if score < candidate.constraints.min_eval_score:
                    reasons.append("mg06_eval_below_min")
                health = self._registry.health(candidate.provider_id)
                if not health.enabled:
                    reasons.append("provider_disabled")
                if not health.healthy:
                    reasons.append("provider_unhealthy")
                profile = self._executor.default_cost_profile(candidate.provider_id)
                if profile.estimated_cost_usd > candidate.constraints.max_cost_usd_per_call:
                    reasons.append("cost_estimate_exceeds_max")
                if profile.estimated_latency_ms > candidate.constraints.max_latency_ms:
                    reasons.append("latency_estimate_exceeds_max")
            if reasons:
                excluded.append({"provider_id": candidate.provider_id, "reasons": reasons})
            else:
                eligible.append(
                    {
                        "provider_id": candidate.provider_id,
                        "constraints": {
                            "max_cost_usd_per_call": candidate.constraints.max_cost_usd_per_call,
                            "max_latency_ms": candidate.constraints.max_latency_ms,
                            "required_data_class_support": sorted(candidate.constraints.required_data_class_support),
                            "min_eval_score": candidate.constraints.min_eval_score,
                        },
                        "mg06_eval_score": provider_eval_score(candidate.provider_id),
                    }
                )
        return {
            "policy_version": routing_policy_version(),
            "task_id": task_id,
            "strategy": spec.strategy.value,
            "eligible": eligible,
            "excluded": excluded,
        }

    def route_request(self, context: GatewayRouteContext) -> Dict[str, Any]:
        spec = load_task_routing_spec(context.task_id)
        if spec is None:
            return self._persist_decision(
                context,
                strategy=RoutingStrategy.PRIMARY_WITH_FALLBACK.value,
                status=GatewayRequestStatus.FAILED,
                decision={"error": "unknown_task"},
                response=None,
            )
        if spec.strategy == RoutingStrategy.DUAL_RUN_ARBITRATE:
            return self._route_dual_run(context, spec)
        return self._route_primary_fallback(context, spec)

    def _route_primary_fallback(self, context: GatewayRouteContext, spec) -> Dict[str, Any]:
        resolution = self.resolve_eligible_candidates(
            tenant_id=context.tenant_id,
            task_id=context.task_id,
            data_class=context.data_class,
        )
        trail: List[Dict[str, Any]] = []
        for entry in resolution["eligible"]:
            provider_id = str(entry["provider_id"])
            result = self._executor.execute(provider_id, context=context, task_id=context.task_id)
            trail.append(
                {
                    "provider_id": provider_id,
                    "succeeded": result.succeeded,
                    "error_code": result.error_code,
                    "latency_ms": result.latency_ms,
                    "cost_usd": result.cost_usd,
                }
            )
            if not result.succeeded:
                continue
            self._record_spend(context.tenant_id, provider_id, result.cost_usd)
            status = (
                GatewayRequestStatus.COMPLETED
                if trail[0]["provider_id"] == provider_id
                else GatewayRequestStatus.FALLBACK_USED
            )
            response = {
                "provider_id": provider_id,
                "merged": False,
                "output": result.validated_output,
                "provenance": result.provenance,
            }
            decision = {
                "policy_version": routing_policy_version(),
                "resolution": resolution,
                "attempt_trail": trail,
                "selected_provider_id": provider_id,
            }
            return self._persist_decision(context, strategy=spec.strategy.value, status=status, decision=decision, response=response)
        decision = {
            "policy_version": routing_policy_version(),
            "resolution": resolution,
            "attempt_trail": trail,
        }
        return self._persist_decision(
            context,
            strategy=spec.strategy.value,
            status=GatewayRequestStatus.NO_ELIGIBLE_PROVIDER,
            decision=decision,
            response=None,
        )

    def _route_dual_run(self, context: GatewayRouteContext, spec) -> Dict[str, Any]:
        provider_ids = list(spec.dual_run_provider_ids or [])
        if len(provider_ids) < 2:
            # Fall back to first two eligible candidates when dual list absent.
            resolution = self.resolve_eligible_candidates(
                tenant_id=context.tenant_id,
                task_id=context.task_id,
                data_class=context.data_class,
            )
            provider_ids = [str(row["provider_id"]) for row in resolution["eligible"][:2]]
        if len(provider_ids) < 2:
            return self._persist_decision(
                context,
                strategy=spec.strategy.value,
                status=GatewayRequestStatus.NO_ELIGIBLE_PROVIDER,
                decision={"error": "dual_run_requires_two_providers"},
                response=None,
            )
        outputs: List[Dict[str, Any]] = []
        trail: List[Dict[str, Any]] = []
        provenance_blocks: List[Dict[str, Any]] = []
        snapshot_keys: List[str] = []
        task_subjects: List[str] = []
        checkpoint = context.checkpoint or "gateway-dual-run"
        for pid in provider_ids[:2]:
            result = self._executor.execute(
                pid,
                context=context,
                task_id=context.task_id,
                disagreement_mode=pid.startswith("external."),
            )
            trail.append(
                {
                    "provider_id": pid,
                    "succeeded": result.succeeded,
                    "error_code": result.error_code,
                    "latency_ms": result.latency_ms,
                    "cost_usd": result.cost_usd,
                }
            )
            if not result.succeeded or not result.validated_output:
                return self._persist_decision(
                    context,
                    strategy=spec.strategy.value,
                    status=GatewayRequestStatus.FAILED,
                    decision={"dual_run_providers": provider_ids, "attempt_trail": trail},
                    response=None,
                )
            self._record_spend(context.tenant_id, pid, result.cost_usd)
            outputs.append(result.validated_output)
            provenance_blocks.append(result.provenance)
            keys = result.provenance.get("snapshot_revision_keys") or []
            if isinstance(keys, list):
                snapshot_keys.extend(str(k) for k in keys)
            subjects = result.provenance.get("task_subjects") or []
            if isinstance(subjects, list):
                task_subjects.extend(str(s) for s in subjects)
        snapshot_keys = sorted(set(snapshot_keys))
        task_subjects = sorted(set(task_subjects))
        batch_id = f"gw-batch-{context.request_id}"
        validated = outputs_to_validated(outputs)
        self._arbitration.register_batch(
            tenant_id=context.tenant_id,
            patient_id=context.patient_id,
            batch_id=batch_id,
            checkpoint=checkpoint,
            outputs=validated,
            snapshot_revision_keys=snapshot_keys,
            task_required_subjects=task_subjects,
        )
        arb_summary = self._arbitration.run_arbitration(
            tenant_id=context.tenant_id,
            patient_id=context.patient_id,
            batch_id=batch_id,
        )
        disagrees, comparisons = has_substantive_disagreement(
            batch_id=batch_id,
            outputs=validated,
            checkpoint=checkpoint,
            snapshot_revision_keys=snapshot_keys,
            task_required_subjects=task_subjects,
        )
        substantive = [
            c for c in comparisons if c.get("relationship") == ClaimRelationship.SUBSTANTIVE_DISAGREEMENT.value
        ]
        if disagrees:
            response = {
                "status_label": "disagreement — clinician adjudication required",
                "merged": False,
                "auto_merge": False,
                "outputs": [
                    {"provider_id": pid, "validated_output": out, "provenance": prov}
                    for pid, out, prov in zip(provider_ids[:2], outputs, provenance_blocks)
                ],
                "arbitration": {
                    "batch_id": batch_id,
                    "summary": arb_summary,
                    "comparisons": comparisons,
                    "substantive_disagreements": substantive,
                },
            }
            decision = {
                "policy_version": routing_policy_version(),
                "dual_run_providers": provider_ids[:2],
                "attempt_trail": trail,
                "arbitration_batch_id": batch_id,
            }
            return self._persist_decision(
                context,
                strategy=spec.strategy.value,
                status=GatewayRequestStatus.DISAGREEMENT_CLINICIAN_ADJUDICATION_REQUIRED,
                decision=decision,
                response=response,
            )
        response = {
            "merged": False,
            "outputs": [
                {"provider_id": pid, "validated_output": out, "provenance": prov}
                for pid, out, prov in zip(provider_ids[:2], outputs, provenance_blocks)
            ],
            "arbitration": {"batch_id": batch_id, "summary": arb_summary, "comparisons": comparisons},
            "note": "No substantive disagreement; outputs still not auto-merged.",
        }
        decision = {
            "policy_version": routing_policy_version(),
            "dual_run_providers": provider_ids[:2],
            "attempt_trail": trail,
            "arbitration_batch_id": batch_id,
        }
        return self._persist_decision(
            context,
            strategy=spec.strategy.value,
            status=GatewayRequestStatus.COMPLETED,
            decision=decision,
            response=response,
        )

    def list_providers(self, *, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
        self._require_admin(principal)
        month = _month_key()
        spend = self._store.list_provider_spend(tenant_id=principal.tenant_id, month_key=month)
        rows: List[Dict[str, Any]] = []
        for definition in self._registry.list_provider_definitions():
            pid = str(definition.get("provider_id") or "")
            health = self._registry.health(pid)
            rows.append(
                {
                    "provider_id": pid,
                    "display_name": definition.get("display_name"),
                    "kind": definition.get("kind"),
                    "external": bool(definition.get("external")),
                    "data_classes": definition.get("data_classes") or [],
                    "enabled": health.enabled,
                    "healthy": health.healthy,
                    "health_detail": health.detail,
                    "mg06_eval_score": provider_eval_score(pid),
                    "month_to_date_spend_usd": round(float(spend.get(pid, 0.0)), 6),
                }
            )
        rows.sort(key=lambda r: str(r.get("provider_id")))
        return {
            "tenant_id": principal.tenant_id,
            "month_key": month,
            "policy_version": routing_policy_version(),
            "providers": rows,
        }

    def get_decision_audit(
        self, *, principal: MedxWorkflowPrincipal, request_id: str
    ) -> Dict[str, Any]:
        self._require_admin(principal)
        row = self._store.get_model_gateway_decision(request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="gateway_decision_not_found")
        if row["tenant_id"] != principal.tenant_id:
            raise HTTPException(status_code=403, detail="tenant_mismatch")
        return {
            "request_id": row["request_id"],
            "tenant_id": row["tenant_id"],
            "task_id": row["task_id"],
            "data_class": row["data_class"],
            "strategy": row["strategy"],
            "status": row["status"],
            "created_at": row["created_at"],
            "decision": row["decision"],
            "response": row["response"],
        }

    def _persist_decision(
        self,
        context: GatewayRouteContext,
        *,
        strategy: str,
        status: GatewayRequestStatus,
        decision: Dict[str, Any],
        response: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        self._store.insert_model_gateway_decision(
            request_id=context.request_id,
            tenant_id=context.tenant_id,
            task_id=context.task_id,
            data_class=context.data_class,
            strategy=strategy,
            status=status.value,
            decision=decision,
            response=response,
        )
        return {
            "request_id": context.request_id,
            "task_id": context.task_id,
            "data_class": context.data_class,
            "strategy": strategy,
            "status": status.value,
            "decision": decision,
            "response": response,
        }

    def _record_spend(self, tenant_id: str, provider_id: str, cost_usd: float) -> None:
        if cost_usd <= 0:
            return
        self._store.add_provider_spend(
            tenant_id=tenant_id,
            provider_id=provider_id,
            month_key=_month_key(),
            delta_usd=cost_usd,
        )

    def _provider_definition(self, provider_id: str) -> Dict[str, Any]:
        for row in self._registry.list_provider_definitions():
            if str(row.get("provider_id")) == provider_id:
                return row
        return {}

    @staticmethod
    def _require_admin(principal: MedxWorkflowPrincipal) -> None:
        if not principal.has_capability(MedxCapability.POLICY_ADMIN):
            raise HTTPException(status_code=403, detail="MEDX model gateway admin capability required")

    @staticmethod
    def new_request_id() -> str:
        return f"gw-req-{uuid.uuid4().hex[:20]}"


@lru_cache(maxsize=1)
def get_medx_model_gateway_service() -> MedxModelGatewayService:
    return MedxModelGatewayService()


def clear_medx_model_gateway_service_cache() -> None:
    get_medx_model_gateway_service.cache_clear()