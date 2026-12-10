"""Bootstrap isolated synthetic release for care episode browser acceptance."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

from src.medical.care_episode_acceptance.constants import (
    CARE_EPISODE_ACCEPTANCE_LABEL,
    SYNTHETIC_PATIENT_DEMO06,
)
from src.medical.care_episode_acceptance.layout import CareEpisodeAcceptanceLayout
from src.medical.care_episode_acceptance.shift_transfer_seed import seed_shift_transfer_obligation
from src.medical.fhir.staging_config import clear_fhir_staging_local_config_cache
from src.medical.follow_up.clock import FixedClock
from src.medical.hospital_acceptance.rehearsal import HospitalAcceptanceRehearsal
from src.medical.patient_companion.follow_up_exchange import build_follow_up_exchange_service
from src.medical.pilot.store_layout import apply_layout
from src.medical.synthetic_case.constants import FIXTURE_ORIGINAL
from src.medical.synthetic_case.service import SyntheticCaseService
from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow
from src.medical.fhir.intake import load_fixture_envelope


def _apply_env(layout: CareEpisodeAcceptanceLayout) -> Dict[str, str]:
    """Pin stores to acceptance tree — operators must not point at shared pilot data."""
    pilot_root = layout.hospital.as_pilot_root()
    pilot_root.mkdir(parents=True, exist_ok=True)
    env = {
        "S3M_MEDX_DEMO_DB": str(layout.demo_sqlite),
        "MEDX_WORKFLOW_DB_PATH": str(pilot_root / "medx_change_brief.sqlite3"),
        "S3M_MEDX_FOLLOW_UP_DB": str(layout.follow_up_db),
        "S3M_MEDX_CASE_DB": str(pilot_root / "medx_case.db"),
        "MEDX_DB_PATH": str(pilot_root / "medx_persistence.db"),
        "S3M_MEDX_PROFILE_DB": str(pilot_root / "medx_patient_profile.db"),
        "S3M_MEDX_FHIR_INTAKE_DB": str(pilot_root / "medx_fhir_intake.db"),
        "S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB": str(pilot_root / "medx_fhir_staging_checkpoint.db"),
        "S3M_MEDX_HOSPITAL_ACCEPTANCE_DIR": str(layout.hospital.root),
    }
    for key, value in env.items():
        os.environ[key] = value
    from src.medical.pilot.store_layout import PilotStoreLayout

    apply_layout(PilotStoreLayout(pilot_root))
    clear_fhir_staging_local_config_cache()
    reset_connection_cache()
    from src.medical.follow_up.service import get_follow_up_inbox_service
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service

    get_follow_up_inbox_service.cache_clear()  # type: ignore[attr-defined]
    get_follow_up_exchange_service.cache_clear()  # type: ignore[attr-defined]
    return env


def bootstrap_isolated_release(
    layout: CareEpisodeAcceptanceLayout,
    *,
    run_hospital_api_rehearsal: bool = False,
    operator_paused: bool = True,
) -> Dict[str, Any]:
    """
    Prepare Prompt 57 isolated synthetic release:
    hospital site policies, demo06 PET stores, workflow demo seed, shift-transfer obligation,
    bilingual patient request, and optional paused operator handoff queue.
    """
    layout.root.mkdir(parents=True, exist_ok=True)
    if layout.follow_up_db.exists():
        layout.follow_up_db.unlink()
    env = _apply_env(layout)

    if operator_paused:
        os.environ["S3M_MEDX_FHIR_STAGING_OPERATIONAL_STATUS"] = "paused"
    else:
        os.environ.pop("S3M_MEDX_FHIR_STAGING_OPERATIONAL_STATUS", None)
    clear_fhir_staging_local_config_cache()

    hospital = HospitalAcceptanceRehearsal(layout.hospital)
    hospital_summary: Dict[str, Any]
    if run_hospital_api_rehearsal:
        hospital_summary = hospital.run(write_record=False, run_pytest=False)
    else:
        hospital_summary = hospital.reset()

    reset_demo_database(db_path=layout.demo_sqlite)
    demo_seed = seed_demo_workflow(db_path=layout.demo_sqlite)
    demo_patient_id = str(demo_seed["patient_id"])

    shift = seed_shift_transfer_obligation(
        db_path=str(layout.follow_up_db), patient_id=SYNTHETIC_PATIENT_DEMO06
    )

    from datetime import datetime, timezone

    clock = FixedClock(datetime(2026, 6, 15, 8, 0, 0, tzinfo=timezone.utc))
    exchange = build_follow_up_exchange_service(db_path=str(layout.follow_up_db), clock=clock)
    patient_ob = seed_shift_transfer_obligation(
        db_path=str(layout.follow_up_db),
        patient_id=demo_patient_id,
        obligation_id="ob-care-episode-patient-v1",
        finding_id="find-care-episode-patient-001",
    )
    info_req = exchange.create_information_request(
        obligation_id=str(patient_ob["obligation_id"]),
        issuing_actor_id="care-team-coordinator",
        purpose="SYNTHETIC care episode symptom check",
        patient_visible_wording="Please describe any cough changes since your last visit.",
        permitted_response_type="text",
        due_at="2099-01-01T00:00:00+00:00",
        clinician_notes="Internal: synthetic acceptance only",
        command_key="care-episode-req-bootstrap",
        expected_revision=int(patient_ob["revision"]),
        locale_wordings={
            "en": "Please describe any cough changes since your last visit.",
            "ar": "يُرجى وصف أي تغيّر في السعال منذ زيارتك الأخيرة.",
        },
        preferred_locale="en",
    )

    operator_handoff: Dict[str, Any] = {}
    if operator_paused:
        case = SyntheticCaseService()
        case.reset_case()
        env_envelope = load_fixture_envelope(str(FIXTURE_ORIGINAL))
        case.import_envelope(env_envelope, process_handoff=False)
        partial = case.process_pending_handoffs(stop_after="pet_source_revision")
        case._handoff.requeue_failed(consumer="pet_source_revision")
        operator_handoff = {
            "partial": partial,
            "stable_task_id": "fu-imaging-nodule-demo",
            "case_id": "demo06",
            "referral_obligation_key": "imaging-nodule-followup",
        }

    role_scripts = {
        "synthetic_label": CARE_EPISODE_ACCEPTANCE_LABEL,
        "clinician": {
            "entry": "/medx-hospital-ehr/",
            "idp_username": "dr.radiologist@hospital-sim.local",
            "encounter_id": "enc-demo06-imaging-2026-02-18",
            "workbench_paths": ["/medx-hospital-workbench/", "/medx-demo/"],
        },
        "coordinator": {
            "entry": "/medx-demo/",
            "fixture_actor": "care-team-coordinator",
            "shift_transfer_obligation_id": shift.get("obligation_id"),
        },
        "patient": {
            "entry": "/medx-patient-demo/",
            "fixture_actor": "synthetic-patient-demo",
            "preferred_locales": ["en", "ar"],
            "request_id": (info_req.get("request") or {}).get("request_id"),
        },
        "operator": {
            "entry": "/medx-operator-demo/",
            "staging_status_path": "/api/medx/fhir/staging/operator/status",
        },
        "site_policies": {
            "alpha": "fixtures/medical/hospital_acceptance/site_alpha_contract_v1.yaml",
            "beta": "fixtures/medical/hospital_acceptance/site_beta_contract_v1.yaml",
        },
    }
    layout.role_scripts.write_text(json.dumps(role_scripts, indent=2, sort_keys=True), encoding="utf-8")

    manifest = {
        "synthetic_label": CARE_EPISODE_ACCEPTANCE_LABEL,
        "release_classification": "isolated_synthetic_release_prompt_57",
        "env": env,
        "hospital_rehearsal": {
            "reset": hospital_summary.get("reset") or bool(hospital_summary.get("summary")),
            "checks_failed": (hospital_summary.get("summary") or {}).get("checks_failed"),
        },
        "demo_seed": {
            "patient_id": demo_seed.get("patient_id"),
            "task_id": demo_seed.get("task_id"),
        },
        "shift_transfer": shift,
        "patient_information_request": {
            "request_id": (info_req.get("request") or {}).get("request_id"),
            "locale_wordings": (info_req.get("request") or {}).get("locale_wordings"),
        },
        "operator_handoff": operator_handoff,
        "role_scripts_path": str(layout.role_scripts),
    }
    return manifest