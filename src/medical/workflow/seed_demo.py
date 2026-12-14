"""Synthetic MEDX demo seed — reproducible care-team scenario for workflow rehearsal."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.pet.personal_baseline_service import get_personal_baseline_service
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.db import (
    get_medx_workflow_connection,
    medx_demo_db_path,
    migrate_schema,
    reset_connection_cache,
)
from src.medical.workflow.demo_change_brief_bridge import (
    reset_demo_change_brief_store,
    seed_demo_change_brief_baseline,
)
from src.medical.patient_companion.binding import seed_companion_binding_for_demo_patient
from src.medical.workflow.review_factory import reset_review_service_caches

from src.medical.workflow.demo_constants import (
    CITED_TEXT,
    DEMO_SYNTHETIC_SEED,
    FOLLOWUP_RECORD_ID,
    IMAGING_RECORD_ID,
    OBLIGATION_KEY,
    RECOMMENDATION_LINE,
    STABLE_TASK_ID,
)


def _original_report_body() -> str:
    return "\n".join(
        [
            "SYNTHETIC CT CHEST REPORT — NOT FOR CLINICAL USE",
            "",
            "Clinical indication: Evaluation of incidental pulmonary nodule.",
            "",
            "Findings:",
            f"- {CITED_TEXT}.",
            "- No pleural effusion.",
            "",
            "Impression:",
            "- Solitary pulmonary nodule, RUL.",
            "",
            "Recommendation:",
            f"- {RECOMMENDATION_LINE}",
        ]
    )


def body_after_unrelated_edit() -> str:
    text = _original_report_body()
    return text.replace(
        "Clinical indication: Evaluation of incidental pulmonary nodule.",
        "Clinical indication: Evaluation of incidental pulmonary nodule (synthetic chart note corrected).",
    )


def apply_material_amendment(body: str) -> str:
    if "Recommend CT follow-up in 3 months" in body:
        return body
    return body.replace(
        "Recommend CT follow-up in 6 months for 8 mm pulmonary nodule (RUL).",
        "Recommend CT follow-up in 3 months for 8 mm pulmonary nodule (RUL).",
    ).replace(
        "- Recommend CT follow-up in 6 months for 8 mm pulmonary nodule (RUL).",
        "- Recommend CT follow-up in 3 months for 8 mm pulmonary nodule (RUL).",
    )


def body_after_material_amendment(from_body: str | None = None) -> str:
    return apply_material_amendment(from_body or _original_report_body())


def _utc_iso(dt: datetime) -> str:
    return dt.replace(tzinfo=timezone.utc).isoformat()


def reset_demo_database(*, db_path: str | Path | None = None) -> Path:
    """Delete and recreate the demo SQLite file at an explicit target path."""
    target = Path(db_path) if db_path else medx_demo_db_path()
    if target.exists():
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    os.environ["S3M_MEDX_DEMO_DB"] = str(target.resolve())
    reset_connection_cache()
    reset_demo_change_brief_store()
    reset_review_service_caches()
    return target


def seed_demo_workflow(*, db_path: str | Path | None = None) -> Dict[str, Any]:
    """Seed actors, patient, imaging report, follow-up result, and closed obligation."""
    if db_path is not None:
        os.environ["S3M_MEDX_DEMO_DB"] = str(Path(db_path).resolve())
        reset_connection_cache()

    migrate_schema()
    conn = get_medx_workflow_connection()

    patient = generate_synthetic_bundle(DEMO_SYNTHETIC_SEED)
    patient_id = patient.patient_id
    display_name = f"SYNTHETIC Demo {patient_id[-6:]}"

    now = datetime.now(timezone.utc)
    event_imaging = now - timedelta(days=120)
    receipt_imaging = event_imaging + timedelta(hours=2)
    event_followup = now - timedelta(days=30)
    receipt_followup = event_followup + timedelta(hours=5)
    reviewed_at = receipt_followup + timedelta(days=1)

    body = _original_report_body()
    span_start = body.index(CITED_TEXT)
    span_end = span_start + len(CITED_TEXT)
    rec_start = body.index(RECOMMENDATION_LINE)
    rec_end = rec_start + len(RECOMMENDATION_LINE)

    conn.execute("DELETE FROM medx_task_event")
    conn.execute("DELETE FROM medx_follow_up_task")
    conn.execute("DELETE FROM medx_impact")
    conn.execute("DELETE FROM medx_amendment")
    conn.execute("DELETE FROM medx_clinical_review")
    conn.execute("DELETE FROM medx_finding")
    conn.execute("DELETE FROM medx_record")
    conn.execute("DELETE FROM patient_contribution_review")
    conn.execute("DELETE FROM patient_contribution_revision")
    conn.execute("DELETE FROM patient_contribution")
    conn.execute("DELETE FROM medx_verified_patient_binding")
    conn.execute("DELETE FROM medx_patient")
    conn.execute("DELETE FROM medx_actor")

    actors = [
        ("care-team-radiologist", "Dr. SYN Radiologist", "radiology", "synthetic-tenant-a"),
        ("care-team-coordinator", "SYN Follow-up Coordinator", "care_coordination", "synthetic-tenant-a"),
    ]
    for actor_id, name, role_label, tenant in actors:
        conn.execute(
            "INSERT INTO medx_actor (actor_id, display_name, role_label, tenant_id) VALUES (?, ?, ?, ?)",
            (actor_id, name, role_label, tenant),
        )

    conn.execute(
        "INSERT INTO medx_patient (patient_id, display_name, synthetic_seed) VALUES (?, ?, ?)",
        (patient_id, display_name, DEMO_SYNTHETIC_SEED),
    )

    source_history = json.dumps(
        [
            {
                "source": "synthetic-radiology-pacs",
                "receipt_time": _utc_iso(receipt_imaging),
                "note": "initial_intake",
            }
        ],
        ensure_ascii=True,
    )
    conn.execute(
        """
        INSERT INTO medx_record
        (record_id, patient_id, record_type, title, body_text, event_time, receipt_time,
         source_system, source_history_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            IMAGING_RECORD_ID,
            patient_id,
            "imaging_report",
            "SYNTHETIC CT Chest",
            body,
            _utc_iso(event_imaging),
            _utc_iso(receipt_imaging),
            "synthetic-radiology-pacs",
            source_history,
        ),
    )

    conn.execute(
        """
        INSERT INTO medx_finding
        (finding_id, record_id, label, cited_text, span_start, span_end)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "find-nodule-rul-demo",
            IMAGING_RECORD_ID,
            "pulmonary_nodule",
            CITED_TEXT,
            span_start,
            span_end,
        ),
    )

    followup_body = "\n".join(
        [
            "SYNTHETIC FOLLOW-UP CT — NOT FOR CLINICAL USE",
            "",
            "Comparison: prior SYNTHETIC CT Chest.",
            f"Finding: Stable {CITED_TEXT}.",
            "",
            "Recommendation:",
            "- Continue routine surveillance per prior report (6-month interval).",
        ]
    )

    conn.execute(
        """
        INSERT INTO medx_record
        (record_id, patient_id, record_type, title, body_text, event_time, receipt_time,
         source_system, source_history_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            FOLLOWUP_RECORD_ID,
            patient_id,
            "follow_up_imaging",
            "SYNTHETIC Follow-up CT Chest",
            followup_body,
            _utc_iso(event_followup),
            _utc_iso(receipt_followup),
            "synthetic-radiology-pacs",
            json.dumps(
                [
                    {
                        "source": "synthetic-radiology-pacs",
                        "receipt_time": _utc_iso(receipt_followup),
                        "note": "follow_up_result",
                    }
                ],
                ensure_ascii=True,
            ),
        ),
    )

    review_id = "rev-followup-demo-001"
    conn.execute(
        """
        INSERT INTO medx_clinical_review
        (review_id, record_id, reviewer_actor_id, reviewed_at, outcome, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            review_id,
            FOLLOWUP_RECORD_ID,
            "care-team-radiologist",
            _utc_iso(reviewed_at),
            "reviewed_stable",
            "Synthetic review: stable nodule, prior 6-month plan acceptable at time of review.",
        ),
    )

    due_at = event_followup + timedelta(days=150)
    conn.execute(
        """
        INSERT INTO medx_follow_up_task
        (task_id, patient_id, obligation_key, status, owner_actor_id, due_at, reopen_reason,
         closure_requirements_json, acknowledged_at, acknowledged_by, closed_at,
         closing_record_id, closing_review_id, prior_review_id)
        VALUES (?, ?, ?, 'closed', ?, ?, NULL, ?, NULL, NULL, ?, ?, ?, ?)
        """,
        (
            STABLE_TASK_ID,
            patient_id,
            OBLIGATION_KEY,
            "care-team-coordinator",
            _utc_iso(due_at),
            json.dumps(
                ["eligible_follow_up_result", "documented_clinical_review"],
                ensure_ascii=True,
            ),
            _utc_iso(reviewed_at + timedelta(hours=1)),
            FOLLOWUP_RECORD_ID,
            review_id,
            review_id,
        ),
    )

    conn.execute(
        """
        INSERT INTO medx_task_event
        (event_id, task_id, event_type, actor_id, at_time, payload_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            f"tev-{uuid.uuid4().hex[:12]}",
            STABLE_TASK_ID,
            "closed",
            "care-team-radiologist",
            _utc_iso(reviewed_at + timedelta(hours=1)),
            json.dumps({"review_id": review_id}, ensure_ascii=True),
        ),
    )

    from src.medical.imaging.seed import seed_multimodal_imaging_case

    imaging_summary = seed_multimodal_imaging_case(
        conn,
        patient_id=patient_id,
        event_prior=event_imaging,
        event_current=event_followup,
        reviewed_at=_utc_iso(reviewed_at),
        review_id=review_id,
    )

    conn.commit()

    change_brief_seed = seed_demo_change_brief_baseline(report_body=body)
    pet = get_personal_baseline_service()
    pet.store.conn.execute("DELETE FROM pet_timeline_baseline")
    pet.store.conn.execute("DELETE FROM pet_baseline_snapshot")
    pet.store.conn.execute("DELETE FROM pet_observation_revision")
    pet.store.conn.commit()
    pet.seed_demo_observations(patient_id, include_bad_unit=False)
    baseline_checkpoint = _utc_iso(now)
    seed_principal = MedxWorkflowPrincipal(
        actor_id="care-team-seed",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset(),
        patient_grants=frozenset({patient_id}),
        source_grants=frozenset({"*"}),
        auth_source="demo_seed",
    )
    baseline = pet.compute_and_persist(
        principal=seed_principal,
        patient_id=patient_id,
        checkpoint_at=baseline_checkpoint,
        change_trigger="demo_seed",
    )

    companion_binding = seed_companion_binding_for_demo_patient(
        patient_id=patient_id, tenant_id="synthetic-tenant-a"
    )

    me_seed: dict[str, Any] = {}
    try:
        from src.medical.me.seed import seed_me_demo_data

        me_seed = seed_me_demo_data(patient_id=patient_id, tenant_id="synthetic-tenant-a")
    except Exception:
        me_seed = {"skipped": True}

    return {
        "synthetic": True,
        "database": str(medx_demo_db_path().resolve()),
        "patient_id": patient_id,
        "patient_companion_binding": companion_binding,
        "patient_me_demo": me_seed,
        "personal_baseline_snapshot_id": baseline.get("snapshot_id"),
        "imaging_record_id": IMAGING_RECORD_ID,
        "followup_record_id": FOLLOWUP_RECORD_ID,
        "task_id": STABLE_TASK_ID,
        "recommendation_span": {"start": rec_start, "end": rec_end},
        "multimodal_imaging": imaging_summary,
        "change_brief": change_brief_seed,
    }