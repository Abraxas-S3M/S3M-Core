"""Care episode browser acceptance — Prompt 57 isolated synthetic release."""

from __future__ import annotations

CARE_EPISODE_ACCEPTANCE_LABEL = "SYNTHETIC_MEDX_CARE_EPISODE_BROWSER_ACCEPTANCE"
ACCEPTANCE_REPORT_SCHEMA = "medx.care_episode_browser_acceptance.v1"
RELEASE_CLASSIFICATION = "isolated_synthetic_release_prompt_57"

# Stable synthetic identifiers referenced in role scripts (no PHI).
SYNTHETIC_TASK_ID = "fu-imaging-nodule-demo"
SYNTHETIC_OBLIGATION_SHIFT_ID = "ob-care-episode-shift-v1"
SYNTHETIC_FINDING_ID = "finding-followup-nodule-001"
SYNTHETIC_PATIENT_ALEX = "patient-demo-alex"
SYNTHETIC_PATIENT_DEMO06 = "patient-demo-06"

PROMPT_SCOPE: dict[int, str] = {
    57: (
        "Browser-based care episode acceptance suite across clinician, coordinator, "
        "patient, and operator entry points with keyboard navigation and versioned report"
    ),
}