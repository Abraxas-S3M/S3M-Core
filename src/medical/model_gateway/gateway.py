"""MedxModelGateway — unified invoke path for internal engines and (future) external APIs."""

from __future__ import annotations

import json
import time
from decimal import Decimal
from functools import lru_cache
from typing import Callable, Dict, Mapping, Optional

from jsonschema import Draft202012Validator

from src.medical.flags import medx_inference_enabled
from src.medical.model_gateway.audit_store import MedxModelGatewayAuditStore, prompt_digest
from src.medical.model_gateway.cost_ledger import MedxModelGatewayCostLedger
from src.medical.model_gateway.models import (
    DataClassification,
    GatewayRequest,
    GatewayResponse,
    ProviderKind,
    TokenUsage,
)
from src.medical.model_gateway.policy import EgressPolicy, estimate_cost_usd, load_egress_policy
from src.medical.model_gateway.providers.base import Provider
from src.medical.model_gateway.providers.s3m_internal import S3MInternalProvider
from src.medical.ai_change_control.prompt_templates import active_prompt_hash
from src.medical.ai_oversight.store import AiOversightStore
from src.medical.model_monitoring.service import get_model_monitoring_service
from src.medical.model_monitoring.suspension import is_route_suspended
from src.medical.registry import MedxModelRegistry
from src.medical.task_router.execution import ModelExecutionGate, get_model_execution_gate


class MedxModelGateway:
    """Fail-closed broker: policy, budgets, admission gate, schema, citations, and audit on every attempt."""

    def __init__(
        self,
        *,
        policy: Optional[EgressPolicy] = None,
        providers: Optional[Mapping[str, Provider]] = None,
        audit_store: Optional[MedxModelGatewayAuditStore] = None,
        cost_ledger: Optional[MedxModelGatewayCostLedger] = None,
        execution_gate: Optional[ModelExecutionGate] = None,
        inference_enabled: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._policy = policy or load_egress_policy()
        self._providers: Dict[str, Provider] = dict(providers or {})
        self._audit = audit_store or MedxModelGatewayAuditStore()
        self._cost_ledger = cost_ledger
        self._gate = execution_gate or get_model_execution_gate()
        self._inference_enabled = inference_enabled or medx_inference_enabled
        self._oversight = AiOversightStore()
        self._registry = MedxModelRegistry.from_config()

    def register_provider(self, provider: Provider) -> None:
        self._providers[provider.provider_id] = provider

    def _ledger(self) -> MedxModelGatewayCostLedger:
        if self._cost_ledger is not None:
            return self._cost_ledger
        self._cost_ledger = MedxModelGatewayCostLedger(self._audit.connection, self._policy)
        return self._cost_ledger

    def _audit_attempt(
        self,
        request: GatewayRequest,
        *,
        provider_id: str,
        model_id: str,
        decision: str,
        reason: str = "",
        usage: Optional[TokenUsage] = None,
        cost_usd: Decimal = Decimal("0"),
    ) -> None:
        digest, stored = prompt_digest(request.messages, request.data_classification)
        u = usage or TokenUsage()
        self._audit.append(
            request_id=request.request_id,
            tenant_id=request.tenant_id,
            provider_id=provider_id,
            model_id=model_id,
            data_classification=request.data_classification,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cached_input_tokens=u.cached_input_tokens,
            cost_usd=cost_usd,
            prompt_sha256=digest,
            prompt_text_stored=stored,
            decision=decision,
            reason=reason,
        )

    def _blocked(self, request: GatewayRequest, reason: str, provider_id: str = "", model_id: str = "") -> GatewayResponse:
        self._audit_attempt(
            request,
            provider_id=provider_id or "none",
            model_id=model_id or "none",
            decision="blocked",
            reason=reason,
        )
        from src.medical.security_events.integration import on_model_gateway_blocked

        on_model_gateway_blocked(
            tenant_id=request.tenant_id,
            reason=reason,
            request_id=request.request_id,
            provider_id=provider_id,
            model_id=model_id,
        )
        return GatewayResponse(request_id=request.request_id, status="blocked", block_reason=reason)

    def _governance_block(self, request: GatewayRequest, model_id: str, provider_id: str) -> Optional[GatewayResponse]:
        deny = self._registry.gateway_lock_deny(model_id)
        if deny:
            return self._blocked(request, deny, provider_id=provider_id, model_id=model_id)
        if is_route_suspended(model_id):
            return self._blocked(request, "model_route_suspended", provider_id=provider_id, model_id=model_id)
        return None

    def _record_observability(
        self,
        request: GatewayRequest,
        *,
        model_id: str,
        decision: str,
        reason: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        citations: Optional[list[str]] = None,
    ) -> None:
        if not model_id or model_id == "none":
            return
        get_model_monitoring_service().ingest_gateway_observation(
            model_id=model_id,
            task_id=request.task_id,
            decision=decision,
            reason=reason,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            age_band=request.age_band,
            sex=request.sex,
            language=request.language,
        )
        lock = self._registry.get_locked_version(model_id)
        template_hash = active_prompt_hash(request.prompt_template_id) if request.prompt_template_id else ""
        self._oversight.append(
            request_id=request.request_id,
            patient_ref=request.patient_ref,
            model_id=model_id,
            model_version_id=lock.version_id if lock else "",
            prompt_template_hash=template_hash,
            inputs_ref=request.inputs_ref or request.request_id,
            citations=citations or [],
            gateway_decision=decision,
        )

    def invoke(self, request: GatewayRequest) -> GatewayResponse:
        if not request.execution_gate_preapproved and not self._inference_enabled():
            return self._blocked(request, "inference_disabled")

        budget = self._ledger().check_budget(request.tenant_id)
        if not budget.allowed:
            return self._blocked(request, budget.reason)

        candidates = self._policy.list_routing_candidates(request)
        selected: Optional[tuple] = None
        last_deny: str = "no_eligible_provider"
        for provider_cfg, model_id, deny_reason in candidates:
            if deny_reason:
                last_deny = deny_reason
                self._audit_attempt(
                    request,
                    provider_id=provider_cfg.provider_id,
                    model_id=model_id or "none",
                    decision="blocked",
                    reason=deny_reason,
                )
                continue
            if model_id:
                blocked = self._governance_block(request, model_id, provider_cfg.provider_id)
                if blocked is not None:
                    self._record_observability(
                        request,
                        model_id=model_id,
                        decision="blocked",
                        reason=blocked.block_reason,
                    )
                    return blocked
            if not model_id:
                last_deny = "provider_has_no_models"
                self._audit_attempt(
                    request,
                    provider_id=provider_cfg.provider_id,
                    model_id="none",
                    decision="blocked",
                    reason=last_deny,
                )
                continue
            impl = self._providers.get(provider_cfg.provider_id)
            if impl is None:
                last_deny = "provider_not_registered"
                self._audit_attempt(
                    request,
                    provider_id=provider_cfg.provider_id,
                    model_id=model_id,
                    decision="blocked",
                    reason=last_deny,
                )
                continue
            if not request.execution_gate_preapproved and not self._gate.try_execute(model_id):
                return self._blocked(
                    request,
                    "model_execution_gate_denied",
                    provider_id=provider_cfg.provider_id,
                    model_id=model_id,
                )
            selected = (provider_cfg, model_id, impl)
            break

        if selected is None:
            return GatewayResponse(
                request_id=request.request_id,
                status="blocked",
                block_reason=last_deny,
            )

        provider_cfg, model_id, impl = selected
        if (
            provider_cfg.kind == ProviderKind.EXTERNAL_API
            and request.data_classification == DataClassification.DEIDENTIFIED
        ):
            from src.medical.model_gateway.deid_attestation import verify_deidentification_attestation

            attestation_deny = verify_deidentification_attestation(request)
            if attestation_deny:
                return self._blocked(
                    request,
                    attestation_deny,
                    provider_id=provider_cfg.provider_id,
                    model_id=model_id,
                )
        pricing = provider_cfg.models[model_id]
        start = time.perf_counter()
        result = impl.invoke(request, model_id=model_id, deadline_ms=request.deadline_ms)
        latency_ms = int((time.perf_counter() - start) * 1000)
        if result.error == "deadline_exceeded" or (
            request.deadline_ms > 0 and latency_ms > request.deadline_ms
        ):
            self._audit_attempt(
                request,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                decision="timeout",
                reason="deadline_exceeded",
                usage=result.usage,
            )
            return GatewayResponse(
                request_id=request.request_id,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                provider_kind=provider_cfg.kind,
                status="timeout",
                block_reason="deadline_exceeded",
                latency_ms=latency_ms,
            )
        if result.error:
            self._audit_attempt(
                request,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                decision="error",
                reason=result.error,
                usage=result.usage,
            )
            return GatewayResponse(
                request_id=request.request_id,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                model_revision=result.model_revision,
                provider_kind=provider_cfg.kind,
                status="error",
                block_reason=result.error,
                latency_ms=latency_ms,
            )

        citations = list(result.citations)
        allowed_refs = set(request.evidence_refs)
        if allowed_refs and not set(citations).issubset(allowed_refs):
            self._audit_attempt(
                request,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                decision="abstained",
                reason="citation_mismatch",
                usage=result.usage,
            )
            return GatewayResponse(
                request_id=request.request_id,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                model_revision=result.model_revision,
                provider_kind=provider_cfg.kind,
                content=result.content,
                parsed=result.parsed,
                citations=citations,
                usage=result.usage,
                status="abstained",
                block_reason="citation_mismatch",
                latency_ms=latency_ms,
            )

        parsed = result.parsed
        if request.response_schema is not None:
            if parsed is None:
                try:
                    parsed = json.loads(result.content)
                except json.JSONDecodeError:
                    parsed = None
            validator = Draft202012Validator(request.response_schema)
            errors = sorted(validator.iter_errors(parsed), key=lambda e: e.path)
            if parsed is None or errors:
                self._audit_attempt(
                    request,
                    provider_id=provider_cfg.provider_id,
                    model_id=model_id,
                    decision="abstained",
                    reason="response_schema_validation_failed",
                    usage=result.usage,
                )
                return GatewayResponse(
                    request_id=request.request_id,
                    provider_id=provider_cfg.provider_id,
                    model_id=model_id,
                    model_revision=result.model_revision,
                    provider_kind=provider_cfg.kind,
                    content=result.content,
                    parsed=parsed,
                    citations=citations,
                    usage=result.usage,
                    status="abstained",
                    block_reason="response_schema_validation_failed",
                    latency_ms=latency_ms,
                )

        cost = estimate_cost_usd(pricing, result.usage)
        post_budget = self._ledger().check_budget(request.tenant_id, incremental_usd=cost)
        if not post_budget.allowed:
            self._audit_attempt(
                request,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                decision="blocked",
                reason="budget_exceeded",
                usage=result.usage,
                cost_usd=cost,
            )
            return GatewayResponse(
                request_id=request.request_id,
                provider_id=provider_cfg.provider_id,
                model_id=model_id,
                model_revision=result.model_revision,
                provider_kind=provider_cfg.kind,
                status="blocked",
                block_reason="budget_exceeded",
                usage=result.usage,
                cost_usd=cost,
                latency_ms=latency_ms,
            )

        self._ledger().record_spend(request.tenant_id, provider_cfg.provider_id, cost)
        self._audit_attempt(
            request,
            provider_id=provider_cfg.provider_id,
            model_id=model_id,
            decision="ok",
            usage=result.usage,
            cost_usd=cost,
        )
        self._record_observability(
            request,
            model_id=model_id,
            decision="ok",
            latency_ms=latency_ms,
            input_tokens=result.usage.input_tokens,
            citations=citations,
        )
        return GatewayResponse(
            request_id=request.request_id,
            provider_id=provider_cfg.provider_id,
            model_id=model_id,
            model_revision=result.model_revision,
            provider_kind=provider_cfg.kind,
            content=result.content,
            parsed=parsed,
            citations=citations,
            usage=result.usage,
            cost_usd=cost,
            latency_ms=latency_ms,
            status="ok",
        )


@lru_cache(maxsize=1)
def get_medx_model_gateway() -> MedxModelGateway:
    """Process-wide gateway with sovereign S3M internal engines registered."""
    gw = MedxModelGateway()
    gw.register_provider(S3MInternalProvider(provider_id="s3m.internal.medgemma"))
    gw.register_provider(S3MInternalProvider(provider_id="s3m.internal.cellgemma"))
    return gw
