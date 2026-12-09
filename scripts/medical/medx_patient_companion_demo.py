#!/usr/bin/env python3
"""Run synthetic two-way patient companion + follow-up exchange (demo CLI)."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.medical.follow_up.clock import FixedClock
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.patient_companion.follow_up_exchange import build_follow_up_exchange_service

PATIENT_ID = "patient-demo-alex"
CLINICIAN = "care-team-coordinator"
PATIENT_ACTOR = "demo-patient-alex"


def main() -> int:
    db = os.environ.get("S3M_MEDX_FOLLOW_UP_DB") or str(ROOT / "data/medical/patient_companion_demo.db")
    clock = FixedClock(datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc))
    svc = build_follow_up_exchange_service(db_path=db, clock=clock)
    router = FollowUpWorkflowRouter(svc._follow_up)
    transitions: list[str] = []

    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "find-demo-pc",
            "patient_id": PATIENT_ID,
            "finding_type": "symptom_check",
            "conclusion": "Chronic cough",
            "revision": 1,
            "recommendation": "Patient update requested",
            "owner_id": CLINICIAN,
        }
    )
    ob_id = seeded["obligation"]["obligation_id"]
    transitions.append("obligation_opened")

    created = svc.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id=CLINICIAN,
        purpose="Interval cough characterization",
        patient_visible_wording="Please describe any change in cough or sputum over the past week.",
        permitted_response_type="text",
        due_at=(clock.now().replace(microsecond=0)).isoformat(),
        clinician_notes="Internal triage note — not shown to patient",
        command_key="demo-req",
        expected_revision=1,
    )
    request_id = created["request"]["request_id"]
    transitions.append("information_request_issued")

    patient_view = svc.patient_home(PATIENT_ID)
    transitions.append(f"patient_phase={patient_view['information_requests'][0]['request']['patient_phase']}")

    submitted = svc.submit_patient_response(
        request_id=request_id,
        patient_actor_id=PATIENT_ACTOR,
        patient_id=PATIENT_ID,
        body="Cough is less frequent; no blood in sputum.",
        command_key="demo-resp",
    )
    transitions.append(f"patient_response_submitted obligation_status={submitted['obligation']['status']}")

    reviewed = svc.clinician_review_response(
        response_id=submitted["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        review_id="demo-review-1",
        command_key="demo-review",
        expected_obligation_revision=submitted["obligation"]["revision"],
    )
    transitions.append(
        f"clinician_review_recorded obligation_still_open={reviewed['obligation_still_open']}"
    )

    closed = svc.close_obligation_with_reviewed_response(
        response_id=submitted["response"]["response_id"],
        clinician_actor_id=CLINICIAN,
        command_key="demo-close",
        expected_obligation_revision=reviewed["obligation"]["revision"],
    )
    transitions.append(f"obligation_closed status={closed['obligation']['status']}")

    print("MEDX patient companion demo (synthetic)")
    print(f"database: {db}")
    print("observed_transitions:")
    for line in transitions:
        print(f"  - {line}")
    print("commands:")
    print("  python3 scripts/medical/medx_patient_companion_demo.py")
    print("  python3 -m pytest tests/medical/test_patient_companion_follow_up.py -q")
    print("clinician_view_sample:")
    print(json.dumps(svc.clinician_bundle_for_obligation(ob_id), indent=2)[:1200], "...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())