"""MG-05 admin read model — providers, spend, budgets; never exposes API keys."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.model_governance.config import list_mg05_providers, load_mg05_providers_doc


def mg05_admin_providers_view() -> Dict[str, Any]:
    doc = load_mg05_providers_doc()
    providers_out: List[Dict[str, Any]] = []
    for row in list_mg05_providers():
        providers_out.append(
            {
                "provider_id": row.get("provider_id"),
                "display_name_en": row.get("display_name_en"),
                "display_name_ar": row.get("display_name_ar"),
                "engine_class": row.get("engine_class"),
                "model_id": row.get("model_id"),
                "model_revision": row.get("model_revision"),
                "enabled": bool(row.get("enabled")),
                "allowed_data_classes": list(row.get("allowed_data_classes") or []),
                "baa_attested": bool(row.get("baa_attested")),
                "zdr_attested": bool(row.get("zdr_attested")),
                "health_status": str(row.get("health_status") or "unknown"),
                "monthly_budget_usd": float(row.get("monthly_budget_usd") or 0),
                "mtd_spend_usd": float(row.get("mtd_spend_usd") or 0),
            }
        )
    return {
        "synthetic_label": str(doc.get("synthetic_label") or "SYNTHETIC_MG05"),
        "policy_version": str(doc.get("policy_version") or ""),
        "metering_period": str(doc.get("metering_period") or ""),
        "default_currency": str(doc.get("default_currency") or "USD"),
        "providers": providers_out,
        "secrets_surface": "none",
    }