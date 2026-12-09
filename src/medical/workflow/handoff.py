"""MEDX radiology workflow API handoff — stable route identifiers for integrators."""

from __future__ import annotations

# Recorded handoff from Prompt 03 citation-dependency work; do not rename without migration.
PATIENT_CHANGES_ROUTE = "/api/medx/workflow/patients/{patient_id}/changes"
ACCEPT_SOURCE_REVISION_ROUTE = "/api/medx/workflow/patients/{patient_id}/sources/{source_id}/revisions"
MARK_BRIEF_READ_ROUTE = "/api/medx/workflow/patients/{patient_id}/changes/read_checkpoint"

FORECAST_ISSUE_ROUTE = "/api/medx/forecast/issue"
FORECAST_HISTORY_ROUTE = "/api/medx/forecast/patients/{patient_id}/history"
FORECAST_COHORT_ROUTE = "/api/medx/forecast/cohort/evaluation"
FORECAST_DEMO_VIEW_ROUTE = "/api/medx/forecast/demo/view"