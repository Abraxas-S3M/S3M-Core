"""MEDX research workspace version pins — reproducibility anchors for synthetic studies."""

from __future__ import annotations

RESEARCH_SCHEMA_VERSION = 1
WORKSPACE_MODULE_VERSION = "medx.research_workspace.v1"
MANIFEST_SCHEMA_VERSION = "medx.research_run_manifest.v1"
EXPORT_SCHEMA_VERSION = "medx.research_export.v1"

# Deterministic analysis bundles referenced from run manifests (no network fetch).
ANALYSIS_CODE_COMPLETENESS = "medx.research.workflow.cohort_completeness.v1"
ANALYSIS_CODE_FORECAST_PERF = "medx.research.workflow.forecast_performance.v1"

METRIC_DEFS_COMPLETENESS = "medx.research.metrics.cohort_completeness.v1"
METRIC_DEFS_FORECAST_PERF = "medx.research.metrics.forecast_performance.v1"

DEFAULT_RESEARCH_POLICY = "medx.research_policy.v1"
DEMO_TENANT_ID = "tenant-medx-research-demo"
SYNTHETIC_LABEL = "SYNTHETIC_AGGREGATE_RESEARCH_ONLY"

# Non-identifying demo sites contributing federated aggregate cells only.
DEMO_SITE_IDS = ("site-alpha", "site-beta", "site-gamma")