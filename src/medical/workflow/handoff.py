"""MEDX radiology workflow API handoff — stable route identifiers for integrators."""

from __future__ import annotations

# Recorded handoff from Prompt 03 citation-dependency work; do not rename without migration.
PATIENT_CHANGES_ROUTE = "/api/medx/workflow/patients/{patient_id}/changes"
ACCEPT_SOURCE_REVISION_ROUTE = "/api/medx/workflow/patients/{patient_id}/sources/{source_id}/revisions"
MARK_BRIEF_READ_ROUTE = "/api/medx/workflow/patients/{patient_id}/changes/read_checkpoint"