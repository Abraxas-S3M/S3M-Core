"""Attach MG-05 provenance chips to specialist proposals — synthetic cost only, no secrets."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.model_governance.config import list_mg05_providers, mg05_producer_bindings, load_mg05_providers_doc


def _provider_by_id() -> Dict[str, Dict[str, Any]]:
    return {str(p["provider_id"]): p for p in list_mg05_providers() if p.get("provider_id")}


def provenance_for_producer(
    *,
    producer_id: str,
    producer_version: str,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Map a workflow producer to an admin-registered provider row (read-only flags)."""
    bindings = mg05_producer_bindings()
    binding = bindings.get(producer_id) or {}
    provider_id = str(binding.get("provider_id") or "")
    providers = _provider_by_id()
    provider = providers.get(provider_id) or {}
    engine_class = str(provider.get("engine_class") or "internal_s3m")
    if not provider and producer_id.startswith("s3m."):
        engine_class = "internal_s3m"
    elif not provider:
        engine_class = "external_vendor"
    doc = load_mg05_providers_doc()
    currency = str(doc.get("default_currency") or "USD")
    cost = float(binding.get("synthetic_cost_usd") or 0.0)
    ts = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    model_id = str(provider.get("model_id") or producer_id)
    model_revision = str(provider.get("model_revision") or producer_version)
    return {
        "provider_id": provider_id or None,
        "engine_class": engine_class,
        "engine_label_key": (
            "provenance_engine_internal" if engine_class == "internal_s3m" else "provenance_engine_external"
        ),
        "model_id": model_id,
        "model_revision": model_revision,
        "producer_id": producer_id,
        "producer_version": producer_version,
        "generated_at": ts,
        "synthetic_cost_usd": cost,
        "currency": currency,
        "draft_status": "clinician_review_required",
    }


def enrich_route_decision_proposals(
    proposals: List[Dict[str, Any]],
    *,
    generated_at: Optional[str] = None,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for proposal in proposals:
        row = dict(proposal)
        row["provenance"] = provenance_for_producer(
            producer_id=str(proposal.get("producer_id") or ""),
            producer_version=str(proposal.get("producer_version") or ""),
            generated_at=generated_at,
        )
        out.append(row)
    return out