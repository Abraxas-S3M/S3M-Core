"""Resolve per-task provider candidate lists from medx_model_routing.yaml."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.config import load_model_gateway_eval_mg06, load_model_routing_config
from src.medical.model_gateway.routing_models import (
    CandidateConstraints,
    RoutingCandidate,
    RoutingStrategy,
    TaskRoutingSpec,
)


def _parse_constraints(raw: Dict[str, Any]) -> CandidateConstraints:
    support = raw.get("required_data_class_support") or []
    if not isinstance(support, list):
        support = []
    return CandidateConstraints(
        max_cost_usd_per_call=float(raw.get("max_cost_usd_per_call", 0)),
        max_latency_ms=int(raw.get("max_latency_ms", 0)),
        required_data_class_support=frozenset(str(x).strip() for x in support if str(x).strip()),
        min_eval_score=float(raw.get("min_eval_score", 0)),
    )


def _parse_candidates(rows: object) -> List[RoutingCandidate]:
    if not isinstance(rows, list):
        return []
    out: List[RoutingCandidate] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        provider_id = str(row.get("provider_id") or "").strip()
        if not provider_id:
            continue
        constraints_raw = row.get("constraints") or {}
        if not isinstance(constraints_raw, dict):
            constraints_raw = {}
        out.append(RoutingCandidate(provider_id=provider_id, constraints=_parse_constraints(constraints_raw)))
    return out


def load_task_routing_spec(task_id: str) -> Optional[TaskRoutingSpec]:
    doc = load_model_routing_config()
    tasks = doc.get("tasks") or {}
    if not isinstance(tasks, dict):
        return None
    raw = tasks.get(task_id)
    if not isinstance(raw, dict):
        return None
    strategy_raw = str(raw.get("strategy") or doc.get("default_strategy") or RoutingStrategy.PRIMARY_WITH_FALLBACK)
    try:
        strategy = RoutingStrategy(strategy_raw)
    except ValueError:
        strategy = RoutingStrategy.PRIMARY_WITH_FALLBACK
    candidates = _parse_candidates(raw.get("candidates"))
    dual_ids = raw.get("dual_run_provider_ids")
    dual_list: Optional[List[str]] = None
    if isinstance(dual_ids, list):
        dual_list = [str(x).strip() for x in dual_ids if str(x).strip()]
    return TaskRoutingSpec(
        task_id=task_id,
        strategy=strategy,
        candidates=candidates,
        dual_run_provider_ids=dual_list,
    )


def provider_eval_score(provider_id: str) -> float:
    doc = load_model_gateway_eval_mg06()
    scores = doc.get("provider_eval_scores") or {}
    if not isinstance(scores, dict):
        return 0.0
    try:
        return float(scores.get(provider_id, 0.0))
    except (TypeError, ValueError):
        return 0.0


def tenant_external_opted_in(tenant_id: str) -> bool:
    doc = load_model_routing_config()
    tenants = doc.get("tenant_external_opt_in") or {}
    if not isinstance(tenants, dict):
        return False
    entry = tenants.get(tenant_id)
    if not isinstance(entry, dict):
        return False
    return bool(entry.get("external_providers_enabled"))