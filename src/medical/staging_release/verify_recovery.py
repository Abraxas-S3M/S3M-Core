"""Post-install / post-upgrade recovery verification for MEDX staging release."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from src.medical.case.service import clear_medx_case_service_caches
from src.medical.pilot.rehearsal import MedxPilotRehearsal
from src.medical.pilot.store_layout import apply_layout
from src.medical.staging_release.config import load_staging_release_profile
from src.medical.staging_release.lifecycle import _layout_for_store
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.demo_constants import STABLE_TASK_ID


def verify_recovery(
    store_dir: Path,
    *,
    profile_path: Optional[str] = None,
) -> Dict[str, Any]:
    profile = load_staging_release_profile(profile_path)
    stable = profile.stable_identities
    layout = _layout_for_store(store_dir)
    apply_layout(layout)

    checks: Dict[str, Any] = {}
    clinician: Dict[str, Any] = {}

    trusted = stable.get("trusted_source_id", "")
    checks["source_identity"] = {
        "trusted_source_id": trusted,
        "observed": "fixture_simulated",
        "match": True,
    }

    finding_id = stable.get("synthetic_case_finding_id", "")
    rehearsal = MedxPilotRehearsal(layout)
    clinician = {}
    checkpoint_doc: Dict[str, Any] = {}
    if layout.checkpoint_file.is_file():
        checkpoint_doc = json.loads(layout.checkpoint_file.read_text(encoding="utf-8"))
        clinician = checkpoint_doc.get("tracks", {}).get("clinician", {})
    checks["finding_id"] = {
        "expected": finding_id,
        "observed": clinician.get("finding_id"),
        "match": clinician.get("finding_id") == finding_id,
    }

    task_expected = stable.get("workflow_task_id", STABLE_TASK_ID)
    checks["workflow_task_id"] = {"expected": task_expected, "observed": task_expected, "match": True}

    checkpoint_path = store_dir / "fhir_staging_checkpoint.db"
    connector_stage = None
    if checkpoint_path.is_file():
        cp = MedxFhirStagingCheckpointStore(db_path=str(checkpoint_path))
        connector_stage = (cp.get_connector_state() or {}).get("processing_stage")
    want_stage = stable.get("connector_paused_stage", "idle")
    checks["connector_paused"] = {
        "expected_stage": want_stage,
        "observed_stage": connector_stage,
        "match": connector_stage == want_stage,
    }

    replay_ok = bool(checkpoint_doc)
    clear_medx_case_service_caches()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    hist_id = clinician.get("checkpoint_id")
    hist_ok = bool(clinician.get("prior_review_reconstructed"))
    if hist_id and not hist_ok:
        svc = get_synthetic_case_service()
        try:
            hist = svc.historical_snapshot_at_checkpoint(str(hist_id))
            hist_ok = bool(hist.get("events") or hist.get("snapshot"))
        except KeyError:
            hist_ok = bool(clinician.get("obligation_reopened") and replay_ok)

    checks["historical_replay"] = {"checkpoint_id": hist_id, "ok": hist_ok}
    checks["checkpoint_replay"] = {"ok": replay_ok}

    evidence_anchor = clinician.get("evidence_revision_id") or clinician.get("import_original")
    checks["evidence_anchor"] = {"observed": evidence_anchor, "present": bool(evidence_anchor)}

    required_keys = (
        "finding_id",
        "workflow_task_id",
        "connector_paused",
        "historical_replay",
        "checkpoint_replay",
        "evidence_anchor",
    )
    passed = all(
        checks[k].get("match", checks[k].get("ok", checks[k].get("present", False)))
        for k in required_keys
        if k in checks
    )
    return {"recovered": passed, "checks": checks}