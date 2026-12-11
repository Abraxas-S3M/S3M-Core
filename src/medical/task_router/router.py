"""MEDX specialist task router — audit decisions, idempotent runs, Prompt 13 validation."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock
from typing import Any, Dict, List, Optional

from src.medical.admission import evaluate_model_admission
from src.medical.handoff.specialist_producer import SpecialistProducerContract, validate_producer_contract
from src.medical.persistence.store import MedxPersistenceStore, get_medx_store
from src.medical.registry import MedxModelRegistry
from src.medical.task_router.execution import get_model_execution_gate
from src.medical.task_router.models import MedxSpecialistTaskRequest, RouteOutcome
from src.medical.task_router.producers import (
    TASK_EXTRACT_IMAGING_FOLLOWUP,
    dispatch_deterministic_producer,
)
from src.medical.task_router.registry import MedxProducerRegistry, ProducerEligibility, ProducerRegistration
from src.medical.task_router.snapshots import (
    SnapshotAccessError,
    TrustedEvidenceSnapshot,
    resolve_trusted_snapshot,
    snapshot_has_modalities,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal


class ProducerTimeoutError(TimeoutError):
    pass


@dataclass
class RouteDecisionRecord:
    policy_version: str
    eligible_producers: List[Dict[str, Any]] = field(default_factory=list)
    exclusions: List[Dict[str, Any]] = field(default_factory=list)
    selection: Optional[str] = None
    snapshot_id: Optional[str] = None
    fallback_outcome: Optional[str] = None
    outcome: str = RouteOutcome.POLICY_DENIED
    detail: str = ""
    model_execution_calls: int = 0
    model_execution_fallback: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "policy_version": self.policy_version,
            "eligible_producers": list(self.eligible_producers),
            "exclusions": list(self.exclusions),
            "selection": self.selection,
            "snapshot_id": self.snapshot_id,
            "fallback_outcome": self.fallback_outcome,
            "outcome": self.outcome,
            "detail": self.detail,
            "model_execution_calls": self.model_execution_calls,
        }
        if self.model_execution_fallback is not None:
            payload["model_execution_fallback"] = dict(self.model_execution_fallback)
        return payload


class MedxTaskRouter:
    """Routes MEDX-only specialist work to YAML-registered producers (never quad-engine)."""

    def __init__(
        self,
        *,
        store: Optional[MedxPersistenceStore] = None,
        registry: Optional[MedxProducerRegistry] = None,
        model_registry: Optional[MedxModelRegistry] = None,
    ) -> None:
        self._store = store or get_medx_store()
        self._registry = registry or MedxProducerRegistry()
        self._model_registry = model_registry or MedxModelRegistry.from_config()
        self._route_lock = Lock()

    def route(
        self,
        request: MedxSpecialistTaskRequest,
        *,
        principal: Optional[MedxWorkflowPrincipal] = None,
        force_primary_timeout: bool = False,
    ) -> Dict[str, Any]:
        with self._route_lock:
            return self._route_locked(
                request,
                principal=principal,
                force_primary_timeout=force_primary_timeout,
            )

    def _route_locked(
        self,
        request: MedxSpecialistTaskRequest,
        *,
        principal: Optional[MedxWorkflowPrincipal] = None,
        force_primary_timeout: bool = False,
    ) -> Dict[str, Any]:
        fingerprint = self._request_fingerprint(request)
        existing = self._store.get_specialist_run_by_fingerprint(request_fingerprint=fingerprint)
        if existing and existing["status"] in {"completed", "abstained"}:
            return self._materialize_response(existing)

        run_id = str(uuid.uuid5(uuid.NAMESPACE_URL, fingerprint))
        decision = RouteDecisionRecord(policy_version=request.policy_version)
        decision.snapshot_id = request.authorized_snapshot_id

        if request.cancel:
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.CANCELLED,
                detail="cancelled_before_execution",
                status="cancelled",
            )

        policy_err = self._validate_policy(request)
        if policy_err:
            decision.outcome = RouteOutcome.POLICY_DENIED
            decision.detail = policy_err
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.POLICY_DENIED,
                detail=policy_err,
                status="denied",
            )

        try:
            snapshot = resolve_trusted_snapshot(
                self._store,
                snapshot_id=request.authorized_snapshot_id,
                tenant_id=request.tenant_id,
                patient_id=request.patient_id,
                principal=principal,
            )
        except SnapshotAccessError as exc:
            outcome = (
                RouteOutcome.INSUFFICIENT_EVIDENCE
                if exc.code in {"unknown_snapshot", "revoked_snapshot"}
                else RouteOutcome.POLICY_DENIED
            )
            decision.outcome = outcome
            decision.detail = f"{exc.code}:{exc.detail}"
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=outcome,
                detail=decision.detail,
                status="abstained" if outcome != RouteOutcome.POLICY_DENIED else "denied",
            )

        task_spec = self._registry.task_spec(request.task_id)
        if task_spec is None:
            decision.detail = "unknown_task"
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.POLICY_DENIED,
                detail=decision.detail,
                status="denied",
            )

        required_modalities = [str(m) for m in (task_spec.get("required_modalities") or [])]
        if not snapshot_has_modalities(snapshot, required_modalities):
            decision.outcome = RouteOutcome.INSUFFICIENT_EVIDENCE
            decision.detail = "missing_required_modality_in_snapshot"
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.INSUFFICIENT_EVIDENCE,
                detail=decision.detail,
                status="abstained",
            )

        candidates = self._registry.producers_for_task(request.task_id)
        eligible: List[ProducerRegistration] = []
        fallback_eligible: List[ProducerRegistration] = []
        for producer in candidates:
            eligibility = self._evaluate_route_candidate(producer, request, snapshot)
            decision.exclusions.append(
                {"producer_id": producer.producer_id, "reasons": eligibility.exclusion_reasons}
            )
            if eligibility.execution_eligible:
                if producer.registration_only and request.preferred_producer_id != producer.producer_id:
                    continue
                if producer.fallback_only:
                    fallback_eligible.append(producer)
                    decision.eligible_producers.append(eligibility.to_dict())
                    continue
                eligible.append(producer)
                decision.eligible_producers.append(eligibility.to_dict())

        if request.preferred_producer_id:
            preferred = self._registry.get(request.preferred_producer_id)
            if preferred is None or request.task_id not in preferred.supported_tasks:
                decision.outcome = RouteOutcome.UNAVAILABLE_PRODUCER
                decision.detail = "preferred_producer_not_registered"
                return self._finalize_run(
                    run_id=run_id,
                    fingerprint=fingerprint,
                    request=request,
                    decision=decision,
                    outcome=RouteOutcome.UNAVAILABLE_PRODUCER,
                    detail=decision.detail,
                    status="failed",
                )
            eligible = [preferred]

        if not eligible:
            decision.outcome = RouteOutcome.UNAVAILABLE_PRODUCER
            decision.detail = "no_execution_eligible_producer"
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.UNAVAILABLE_PRODUCER,
                detail=decision.detail,
                status="failed",
            )

        eligible.sort(key=lambda p: p.producer_id)
        fallback_eligible.sort(key=lambda p: p.producer_id)
        if request.task_id == TASK_EXTRACT_IMAGING_FOLLOWUP and len(eligible) > 1:
            model_ready = [
                p
                for p in eligible
                if p.execution_mode == "model"
                and p.model_id
                and evaluate_model_admission(p.model_id).inference_allowed
            ]
            deterministic_ready = [p for p in eligible if p.execution_mode == "deterministic"]
            if model_ready and deterministic_ready:
                eligible = model_ready + [p for p in eligible if p not in model_ready]
        primary = eligible[0]
        fallbacks = list(fallback_eligible)
        decision.selection = primary.producer_id

        contract: Optional[SpecialistProducerContract] = None
        outcome = RouteOutcome.COMPLETED
        detail = ""
        status = "completed"
        proposal_id: Optional[str] = None

        try:
            contract = self._execute_producer(
                primary,
                snapshot=snapshot,
                request=request,
                force_timeout=force_primary_timeout,
                decision=decision,
            )
        except ProducerTimeoutError:
            decision.fallback_outcome = "primary_timeout"
            if fallbacks:
                try:
                    contract = self._execute_producer(
                        fallbacks[0],
                        snapshot=snapshot,
                        request=request,
                        decision=decision,
                    )
                    decision.selection = fallbacks[0].producer_id
                    outcome = RouteOutcome.PARTIAL_RESULTS
                    status = "completed"
                    detail = "fallback_after_primary_timeout"
                except Exception as exc:  # noqa: BLE001 — route records failure class for reviewers
                    decision.outcome = RouteOutcome.DEADLINE_EXPIRED
                    return self._finalize_run(
                        run_id=run_id,
                        fingerprint=fingerprint,
                        request=request,
                        decision=decision,
                        outcome=RouteOutcome.DEADLINE_EXPIRED,
                        detail=str(exc),
                        status="failed",
                    )
            else:
                decision.outcome = RouteOutcome.DEADLINE_EXPIRED
                return self._finalize_run(
                    run_id=run_id,
                    fingerprint=fingerprint,
                    request=request,
                    decision=decision,
                    outcome=RouteOutcome.DEADLINE_EXPIRED,
                    detail="producer_timeout",
                    status="failed",
                )
        except RuntimeError as exc:
            if "inadmissible" in str(exc):
                decision.outcome = RouteOutcome.INADMISSIBLE_PRODUCER
                return self._finalize_run(
                    run_id=run_id,
                    fingerprint=fingerprint,
                    request=request,
                    decision=decision,
                    outcome=RouteOutcome.INADMISSIBLE_PRODUCER,
                    detail=str(exc),
                    status="failed",
                )
            raise

        if contract is None:
            decision.outcome = RouteOutcome.UNAVAILABLE_PRODUCER
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.UNAVAILABLE_PRODUCER,
                detail="producer_returned_no_contract",
                status="failed",
            )

        if contract.abstention_reasons:
            decision.outcome = RouteOutcome.ABSTAINED
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.ABSTAINED,
                detail=";".join(contract.abstention_reasons),
                status="abstained",
                contract=contract,
            )

        validation = validate_producer_contract(contract, registry=self._model_registry)
        if not all(r.passed for r in validation):
            decision.outcome = RouteOutcome.INVALID_RESPONSE
            return self._finalize_run(
                run_id=run_id,
                fingerprint=fingerprint,
                request=request,
                decision=decision,
                outcome=RouteOutcome.INVALID_RESPONSE,
                detail="validation_failed",
                status="failed",
                contract=contract,
                validation=validation,
            )

        proposal_id = str(uuid.uuid4())
        with self._store.transaction() as conn:
            self._store.store_specialist_proposal(
                conn,
                proposal_id=proposal_id,
                run_id=run_id,
                tenant_id=request.tenant_id,
                contract=contract.to_dict(),
            )

        decision.outcome = outcome
        decision.detail = detail or "ok"
        decision.model_execution_calls = get_model_execution_gate().call_count
        return self._finalize_run(
            run_id=run_id,
            fingerprint=fingerprint,
            request=request,
            decision=decision,
            outcome=outcome,
            detail=decision.detail,
            status=status,
            contract=contract,
            proposal_id=proposal_id,
        )

    def get_run_audit(self, *, run_id: str) -> Optional[Dict[str, Any]]:
        run = self._store.get_specialist_run(run_id=run_id)
        if run is None:
            return None
        decisions = self._store.list_route_decisions(run_id=run_id)
        return {"run": run, "decisions": decisions}

    def _validate_policy(self, request: MedxSpecialistTaskRequest) -> Optional[str]:
        if request.policy_version != self._registry.policy_version:
            return "policy_version_mismatch"
        spec = self._registry.task_spec(request.task_id)
        if spec is None:
            return "unknown_task"
        allowed = {str(p) for p in (spec.get("allowed_purposes") or [])}
        if request.purpose not in allowed:
            return "invalid_purpose"
        required = set(str(m) for m in (spec.get("required_modalities") or []))
        if not required.issubset(set(request.available_modalities)):
            return "missing_request_modality"
        return None

    def _evaluate_route_candidate(
        self,
        producer: ProducerRegistration,
        request: MedxSpecialistTaskRequest,
        snapshot: TrustedEvidenceSnapshot,
    ) -> ProducerEligibility:
        eligibility = self._registry.evaluate_execution_eligibility(producer, registry=self._model_registry)
        reasons = list(eligibility.exclusion_reasons)
        req_modalities = producer.input_requirements.get("modalities") or []
        if req_modalities and not snapshot_has_modalities(snapshot, [str(m) for m in req_modalities]):
            reasons.append("snapshot_missing_producer_modality")
        min_keys = int(producer.input_requirements.get("min_source_revision_keys") or 0)
        if len(snapshot.source_revision_keys) < min_keys:
            reasons.append("insufficient_source_revision_keys")
        if producer.adapter_id and not self._registry.adapter_registered(producer.adapter_id):
            reasons.append(f"adapter_not_registered:{producer.adapter_id}")
        return ProducerEligibility(
            producer_id=producer.producer_id,
            registered=True,
            execution_eligible=len(reasons) == 0,
            exclusion_reasons=reasons,
        )

    def _execute_producer(
        self,
        producer: ProducerRegistration,
        *,
        snapshot: TrustedEvidenceSnapshot,
        request: MedxSpecialistTaskRequest,
        force_timeout: bool = False,
        decision: Optional[RouteDecisionRecord] = None,
    ) -> SpecialistProducerContract:
        timeout_ms = producer.timeout_ms
        if request.deadline_ms is not None:
            timeout_ms = min(timeout_ms, request.deadline_ms)
        if force_timeout:
            raise ProducerTimeoutError("forced_primary_timeout_for_fallback")

        if producer.execution_mode == "model":
            from src.medical.model_gateway.contract import (
                build_gateway_request,
                deterministic_fallback_audit,
                gateway_response_to_contract,
                is_blocked_or_abstained,
            )
            from src.medical.model_gateway.gateway import get_medx_model_gateway
            from src.medical.task_router.producers import produce_extract_imaging_followup_recommendation

            if not producer.model_id:
                raise RuntimeError("inadmissible:model_producer_missing_id")
            gate_open = get_model_execution_gate().try_execute(producer.model_id)
            if not gate_open:
                if producer.registration_only:
                    raise RuntimeError("inadmissible:model_inference_blocked")
                fallback_detail = deterministic_fallback_audit(
                    reason="model_execution_gate_closed",
                    model_id=producer.model_id,
                )
                if decision is not None:
                    decision.model_execution_fallback = fallback_detail
                return dispatch_deterministic_producer(
                    producer,
                    snapshot=snapshot,
                    purpose=request.purpose,
                    task_id=request.task_id,
                    task_params=request.task_params,
                )

            if request.task_id == TASK_EXTRACT_IMAGING_FOLLOWUP:
                started = time.monotonic()
                contract = produce_extract_imaging_followup_recommendation(
                    registration=producer,
                    snapshot=snapshot,
                    purpose=request.purpose,
                    task_params=request.task_params,
                )
                elapsed_ms = (time.monotonic() - started) * 1000.0
                if elapsed_ms > timeout_ms and not producer.fallback_only:
                    raise ProducerTimeoutError(f"producer exceeded {timeout_ms}ms")
                return contract

            gateway_request = build_gateway_request(
                producer=producer,
                snapshot=snapshot,
                purpose=request.purpose,
                task_id=request.task_id,
                task_params=request.task_params,
            )
            gateway_response = get_medx_model_gateway().invoke(gateway_request)
            if is_blocked_or_abstained(gateway_response):
                if producer.registration_only:
                    raise RuntimeError("inadmissible:model_inference_blocked")
                fallback_detail = deterministic_fallback_audit(
                    reason=f"gateway_{gateway_response.status}",
                    model_id=producer.model_id,
                    gateway=gateway_response.model_dump(mode="json"),
                )
                if decision is not None:
                    decision.model_execution_fallback = fallback_detail
                return dispatch_deterministic_producer(
                    producer,
                    snapshot=snapshot,
                    purpose=request.purpose,
                    task_id=request.task_id,
                    task_params=request.task_params,
                )
            started = time.monotonic()
            contract = gateway_response_to_contract(
                gateway_response,
                producer=producer,
                snapshot=snapshot,
                purpose=request.purpose,
                task_id=request.task_id,
            )
            elapsed_ms = (time.monotonic() - started) * 1000.0
            if elapsed_ms > timeout_ms and not producer.fallback_only:
                raise ProducerTimeoutError(f"producer exceeded {timeout_ms}ms")
            return contract

        started = time.monotonic()

        def _run() -> SpecialistProducerContract:
            return dispatch_deterministic_producer(
                producer,
                snapshot=snapshot,
                purpose=request.purpose,
                task_id=request.task_id,
                task_params=request.task_params,
            )

        contract = _run()
        elapsed_ms = (time.monotonic() - started) * 1000.0
        if elapsed_ms > timeout_ms and not producer.fallback_only:
            raise ProducerTimeoutError(f"producer exceeded {timeout_ms}ms")
        return contract

    def _request_fingerprint(self, request: MedxSpecialistTaskRequest) -> str:
        canonical = {
            "tenant_id": request.tenant_id,
            "patient_id": request.patient_id,
            "task_id": request.task_id,
            "snapshot_id": request.authorized_snapshot_id,
            "purpose": request.purpose,
            "policy_version": request.policy_version,
            "modalities": sorted(request.available_modalities),
            "task_params": request.task_params,
            "preferred_producer_id": request.preferred_producer_id,
        }
        raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()

    def _finalize_run(
        self,
        *,
        run_id: str,
        fingerprint: str,
        request: MedxSpecialistTaskRequest,
        decision: RouteDecisionRecord,
        outcome: str,
        detail: str,
        status: str,
        contract: Optional[SpecialistProducerContract] = None,
        proposal_id: Optional[str] = None,
        validation: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        decision.outcome = outcome
        if not decision.detail:
            decision.detail = detail
        body: Dict[str, Any] = {
            "run_id": run_id,
            "request_fingerprint": fingerprint,
            "status": status,
            "outcome": outcome,
            "detail": detail,
            "decision": decision.to_dict(),
        }
        if contract is not None:
            body["contract"] = contract.to_dict()
        if validation is not None:
            body["validation_results"] = [v.to_dict() for v in validation]
        if proposal_id:
            body["proposal_id"] = proposal_id

        with self._store.transaction() as conn:
            existing = self._store.get_specialist_run_by_fingerprint(request_fingerprint=fingerprint)
            if existing is None:
                try:
                    self._store.insert_specialist_run(
                        conn,
                        run_id=run_id,
                        request_fingerprint=fingerprint,
                        tenant_id=request.tenant_id,
                        patient_id=request.patient_id,
                        task_id=request.task_id,
                        snapshot_id=request.authorized_snapshot_id,
                        policy_version=request.policy_version,
                        status=status,
                        outcome=outcome,
                        proposal_id=proposal_id,
                    )
                except Exception:
                    existing = self._store.get_specialist_run_by_fingerprint(request_fingerprint=fingerprint)
            if existing:
                body["run_id"] = existing["run_id"]
                self._store.update_specialist_run(
                    conn,
                    run_id=existing["run_id"],
                    status=status,
                    outcome=outcome,
                    proposal_id=proposal_id,
                )
                self._store.append_route_decision(conn, run_id=existing["run_id"], decision=decision.to_dict())
            else:
                self._store.append_route_decision(conn, run_id=run_id, decision=decision.to_dict())

        body["decisions"] = self._store.list_route_decisions(run_id=body["run_id"])
        return body

    def _materialize_response(self, run: Dict[str, Any]) -> Dict[str, Any]:
        decisions = self._store.list_route_decisions(run_id=run["run_id"])
        latest = decisions[-1]["decision"] if decisions else {}
        return {
            "run_id": run["run_id"],
            "request_fingerprint": run["request_fingerprint"],
            "status": run["status"],
            "outcome": run["outcome"],
            "detail": latest.get("detail", ""),
            "decision": latest,
            "decisions": decisions,
            "proposal_id": run.get("proposal_id"),
            "idempotent_replay": True,
        }


@lru_cache(maxsize=1)
def get_medx_task_router() -> MedxTaskRouter:
    return MedxTaskRouter()
