"""Monitoring service — metrics, drift, auto-suspend, and human re-enable."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List, Optional, Set

from src.medical.model_monitoring.config import load_model_monitoring_config
from src.medical.model_monitoring.metrics import (
    GatewayObservation,
    subgroup_slice_metrics,
    summarize_observations,
    thresholds_breached,
)
from src.medical.model_monitoring.models import (
    ClinicianFeedbackRequest,
    ModelMetricsSummary,
    ModelMonitoringHealthResponse,
    MonitoringDashboardResponse,
    ReenableRouteRequest,
    RouteSuspensionState,
)
from src.medical.ai_oversight.store import AiOversightStore
from src.medical.model_monitoring.store import ModelMonitoringStore
from src.medical.platform_hooks import append_audit
from src.medical.registry import MedxModelRegistry
from src.medical.workflow.principal import MedxWorkflowPrincipal


class ModelMonitoringService:
    def __init__(
        self,
        *,
        store: Optional[ModelMonitoringStore] = None,
        oversight: Optional[AiOversightStore] = None,
    ) -> None:
        self._store = store or ModelMonitoringStore()
        self._oversight = oversight or AiOversightStore()

    def health(self, *, principal: MedxWorkflowPrincipal) -> ModelMonitoringHealthResponse:
        _ = principal
        return ModelMonitoringHealthResponse()

    def ingest_gateway_observation(
        self,
        *,
        model_id: str,
        task_id: str,
        decision: str,
        reason: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        age_band: str = "unspecified",
        sex: str = "unspecified",
        language: str = "en",
    ) -> None:
        if not model_id or model_id == "none":
            return
        self._store.record_gateway_event(
            model_id=model_id,
            task_id=task_id,
            decision=decision,
            reason=reason,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            age_band=age_band,
            sex=sex,
            language=language,
        )
        self._maybe_auto_suspend(model_id)

    def record_feedback(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        body: ClinicianFeedbackRequest,
    ) -> Dict[str, str]:
        feedback_id = self._store.record_clinician_feedback(
            request_id=body.request_id,
            model_id=body.model_id,
            patient_ref=body.patient_ref,
            action=body.action,
            notes=body.notes,
        )
        append_audit(
            "model_monitoring",
            "clinician_feedback",
            {"feedback_id": feedback_id, "action": body.action, "model_id": body.model_id},
        )
        self._oversight.update_clinician_action(request_id=body.request_id, action=body.action)
        self._maybe_auto_suspend(body.model_id)
        return {"feedback_id": feedback_id, "draft_notice": "DRAFT — clinician review required"}

    def reenable_route(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        model_id: str,
        body: ReenableRouteRequest,
    ) -> RouteSuspensionState:
        actor = principal.actor_id or "synthetic_admin"
        state = self._store.reenable_route(model_id, reason=body.reason, actor=actor)
        append_audit(
            "model_monitoring",
            "route_reenabled",
            {"model_id": model_id, "reason": body.reason, "actor": actor},
        )
        return state

    def dashboard(self, *, principal: MedxWorkflowPrincipal) -> MonitoringDashboardResponse:
        _ = principal
        cfg = load_model_monitoring_config()
        model_ids = self._discover_model_ids()
        models: List[ModelMetricsSummary] = []
        for mid in sorted(model_ids):
            models.append(self._metrics_for_model(mid, cfg))
        return MonitoringDashboardResponse(
            models=models,
            suspensions=self._store.list_suspensions(),
        )

    def _discover_model_ids(self) -> Set[str]:
        ids: Set[str] = set()
        for row in self._store.list_events(limit=1000):
            ids.add(str(row.get("model_id") or ""))
        for row in self._store.list_feedback(limit=1000):
            ids.add(str(row.get("model_id") or ""))
        for entry in MedxModelRegistry.from_config().entries:
            ids.add(entry.model_id)
        ids.discard("")
        return ids

    def _observations_for_model(self, model_id: str) -> List[GatewayObservation]:
        obs: List[GatewayObservation] = []
        for row in self._store.list_events(model_id=model_id, limit=1000):
            obs.append(
                GatewayObservation(
                    model_id=model_id,
                    task_id=str(row.get("task_id") or ""),
                    decision=str(row.get("decision") or ""),
                    reason=str(row.get("reason") or ""),
                    latency_ms=int(row.get("latency_ms") or 0),
                    input_tokens=int(row.get("input_tokens") or 0),
                    age_band=str(row.get("age_band") or "unspecified"),
                    sex=str(row.get("sex") or "unspecified"),
                    language=str(row.get("language") or "en"),
                )
            )
        return obs

    def _reject_rate(self, model_id: str) -> float:
        rows = self._store.list_feedback(model_id=model_id, limit=1000)
        if not rows:
            return 0.0
        rejects = sum(1 for r in rows if r.get("action") == "reject")
        return rejects / len(rows)

    def _metrics_for_model(self, model_id: str, cfg: Dict[str, Any]) -> ModelMetricsSummary:
        observations = self._observations_for_model(model_id)
        ref = (cfg.get("synthetic_reference_profile") or {}).get("cohort_counts", {})
        age_expected = ref.get("age_band") if isinstance(ref, dict) else {}
        summary = summarize_observations(
            observations,
            age_field_expected=age_expected if isinstance(age_expected, dict) else None,
        )
        reject_rate = self._reject_rate(model_id)
        metric_cfg = {
            **(cfg.get("metrics") or {}),
            "drift": cfg.get("drift") or {},
        }
        breached = thresholds_breached(summary, thresholds=metric_cfg, reject_rate=reject_rate)
        subgroup_cfg = cfg.get("subgroups") or []
        slices: Dict[str, Any] = {}
        if isinstance(subgroup_cfg, list):
            for field in subgroup_cfg:
                if isinstance(field, str):
                    slices[field] = subgroup_slice_metrics(observations, field)
        suspension = self._store.get_suspension(model_id)
        return ModelMetricsSummary(
            model_id=model_id,
            sample_count=int(summary.get("sample_count", 0)),
            abstention_rate=float(summary.get("abstention_rate", 0.0)),
            citation_failure_rate=float(summary.get("citation_failure_rate", 0.0)),
            clinician_reject_rate=reject_rate,
            latency_p95_ms=float(summary.get("latency_p95_ms", 0.0)),
            population_stability_index=float(summary.get("population_stability_index", 0.0)),
            subgroup_slices=slices,
            thresholds_breached=breached,
            suspended=suspension.suspended,
        )

    def _maybe_auto_suspend(self, model_id: str) -> None:
        cfg = load_model_monitoring_config()
        alerting = cfg.get("alerting") or {}
        if not alerting.get("auto_suspend_on_breach", True):
            return
        metrics = self._metrics_for_model(model_id, cfg)
        if not metrics.thresholds_breached:
            return
        reason = "threshold_breach:" + ",".join(metrics.thresholds_breached)
        self._store.suspend_route(model_id, reason=reason)
        append_audit(
            "model_monitoring",
            "route_auto_suspended",
            {"model_id": model_id, "reason": reason},
        )


@lru_cache(maxsize=1)
def get_model_monitoring_service() -> ModelMonitoringService:
    return ModelMonitoringService()
