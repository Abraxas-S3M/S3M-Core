#!/usr/bin/env python3
"""Emit read-only Sovereign Nine active-integration readiness JSON (no GPU / no inference)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from src.acquisition.sovereign_nine.active.gpu_profiles import (  # noqa: E402
    integration_priority_hardware_summary,
    load_gpu_profiles,
)
from src.acquisition.sovereign_nine.active.pathway import pathway_report  # noqa: E402
from src.acquisition.sovereign_nine.active.registry import load_active_registry  # noqa: E402
from src.acquisition.sovereign_nine.catalog import load_catalog, validate_destination_policy  # noqa: E402
from src.acquisition.sovereign_nine.vault_layout import model_vault_map, tier_prefixes  # noqa: E402
from src.integrations.sovereign_nine.orchestrator_routing import build_orchestrator_sovereign_plan  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Sovereign Nine active pathway readiness (read-only).")
    parser.add_argument("--catalog", default="configs/sovereign_nine/acquisition_catalog.yaml")
    parser.add_argument("--output", default="reports/sovereign_nine_active_readiness.json")
    args = parser.parse_args()

    catalog = load_catalog(args.catalog)
    registry = load_active_registry(catalog_path=args.catalog)
    profiles = load_gpu_profiles()
    tiers = tier_prefixes(catalog)

    report = {
        "catalog_stage": catalog.stage,
        "destination_policy_ok": validate_destination_policy(catalog) == [],
        "vault_tiers": tiers.__dict__,
        "vault_by_model": model_vault_map(catalog),
        "inference_activation_gate": registry.inference_activation_gate,
        "integration_priority": list(registry.integration_priority),
        "pathway": pathway_report(registry.models),
        "gpu_priority": integration_priority_hardware_summary(profiles, registry.integration_priority),
        "orchestrator_plan": build_orchestrator_sovereign_plan().routes,
    }

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(str(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())