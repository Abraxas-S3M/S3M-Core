"""Seed synthetic multimodal imaging case — prior/current studies and evidence bindings."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict

from src.medical.imaging.constants import (
    ANNOTATION_PRIOR_V1_ID,
    ANNOTATION_PRIOR_V2_ID,
    CHECKPOINT_DEMO_ID,
    DEMO_IMAGING_SOURCE,
    INSTANCE_CURRENT_LOCAL_ID,
    INSTANCE_MISSING_LOCAL_ID,
    INSTANCE_PRIOR_LOCAL_ID,
    INTERPRETATION_V1_ID,
    REPORT_REVISION_V1_ID,
    REVIEW_PIN_DEMO_ID,
    SERIES_CURRENT_LOCAL_ID,
    SERIES_PRIOR_LOCAL_ID,
    STUDY_CURRENT_LOCAL_ID,
    STUDY_PRIOR_LOCAL_ID,
    STUDY_WRONG_PATIENT_LOCAL_ID,
    WRONG_PATIENT_ID,
)
from src.medical.imaging.fhir_bindings import diagnostic_report_binding, imaging_study_binding
from src.medical.imaging.store import ensure_imaging_schema, study_key_for, upsert_study
from src.medical.workflow.seed_demo import (
    CITED_TEXT,
    DEMO_SYNTHETIC_SEED,
    IMAGING_RECORD_ID,
    _original_report_body,
    _utc_iso,
)


def _ensure_fixture_assets() -> None:
    """Labeled SVG fixtures are shipped in-repo; generation is a no-op when present."""
    from src.medical.imaging.media import fixture_root

    root = fixture_root()
    root.mkdir(parents=True, exist_ok=True)
    prior = root / "prior_key_slice.svg"
    if not prior.is_file():
        prior.write_text(_labeled_svg("SYNTHETIC PRIOR CT — RUL 8mm NODULE"), encoding="utf-8")
    current = root / "current_key_slice.svg"
    if not current.is_file():
        current.write_text(_labeled_svg("SYNTHETIC CURRENT CT — STABLE RUL NODULE"), encoding="utf-8")
    for name, label in (
        ("prior_key_thumb.svg", "PRIOR THUMB"),
        ("current_key_thumb.svg", "CURRENT THUMB"),
    ):
        path = root / name
        if not path.is_file():
            path.write_text(_labeled_svg(label), encoding="utf-8")


def _labeled_svg(title: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="480" height="320">
  <rect width="100%" height="100%" fill="#1a2332"/>
  <text x="24" y="48" fill="#f4c542" font-size="20" font-family="monospace">{title}</text>
  <text x="24" y="280" fill="#9fb3c8" font-size="14" font-family="monospace">NOT FOR CLINICAL USE</text>
  <circle cx="320" cy="160" r="18" fill="none" stroke="#e85d4c" stroke-width="3"/>
</svg>
"""


def seed_multimodal_imaging_case(
    conn: sqlite3.Connection,
    *,
    patient_id: str,
    event_prior,
    event_current,
    reviewed_at: str,
    review_id: str,
) -> Dict[str, Any]:
    """Populate imaging tables for demo patient; call after workflow seed."""
    ensure_imaging_schema(conn)
    _ensure_fixture_assets()

    study_prior_key = study_key_for(DEMO_IMAGING_SOURCE, STUDY_PRIOR_LOCAL_ID)
    study_current_key = study_key_for(DEMO_IMAGING_SOURCE, STUDY_CURRENT_LOCAL_ID)
    study_wrong_key = study_key_for(DEMO_IMAGING_SOURCE, STUDY_WRONG_PATIENT_LOCAL_ID)

    upsert_study(
        conn,
        {
            "study_key": study_prior_key,
            "source_system": DEMO_IMAGING_SOURCE,
            "local_id": STUDY_PRIOR_LOCAL_ID,
            "patient_id": patient_id,
            "acquisition_time": _utc_iso(event_prior),
            "modality": "CT",
            "version": 1,
            "patient_binding_verified": True,
            "fhir_imaging_study_id": "ImagingStudy/syn-prior-ct",
            "label": "SYNTHETIC CT Chest — index study",
        },
    )
    upsert_study(
        conn,
        {
            "study_key": study_current_key,
            "source_system": DEMO_IMAGING_SOURCE,
            "local_id": STUDY_CURRENT_LOCAL_ID,
            "patient_id": patient_id,
            "acquisition_time": _utc_iso(event_current),
            "modality": "CT",
            "version": 1,
            "patient_binding_verified": True,
            "fhir_imaging_study_id": "ImagingStudy/syn-current-ct",
            "label": "SYNTHETIC CT Chest — follow-up study",
        },
    )
    upsert_study(
        conn,
        {
            "study_key": study_wrong_key,
            "source_system": DEMO_IMAGING_SOURCE,
            "local_id": STUDY_WRONG_PATIENT_LOCAL_ID,
            "patient_id": WRONG_PATIENT_ID,
            "acquisition_time": _utc_iso(event_prior),
            "modality": "CT",
            "version": 1,
            "patient_binding_verified": False,
            "fhir_imaging_study_id": "ImagingStudy/syn-wrong-bind",
            "label": "SYNTHETIC — wrong patient binding (test)",
        },
    )

    series_prior_key = study_key_for(DEMO_IMAGING_SOURCE, SERIES_PRIOR_LOCAL_ID)
    series_current_key = study_key_for(DEMO_IMAGING_SOURCE, SERIES_CURRENT_LOCAL_ID)
    for row in (
        (series_prior_key, study_prior_key, SERIES_PRIOR_LOCAL_ID, 1),
        (series_current_key, study_current_key, SERIES_CURRENT_LOCAL_ID, 1),
    ):
        conn.execute(
            """
            INSERT OR REPLACE INTO medx_imaging_series
            (series_key, study_key, source_system, local_id, series_number, modality, version)
            VALUES (?, ?, ?, ?, ?, 'CT', 1)
            """,
            (row[0], row[1], DEMO_IMAGING_SOURCE, row[2], row[3]),
        )

    inst_prior_key = study_key_for(DEMO_IMAGING_SOURCE, INSTANCE_PRIOR_LOCAL_ID)
    inst_current_key = study_key_for(DEMO_IMAGING_SOURCE, INSTANCE_CURRENT_LOCAL_ID)
    inst_missing_key = study_key_for(DEMO_IMAGING_SOURCE, INSTANCE_MISSING_LOCAL_ID)
    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_instance
        (instance_key, series_key, study_key, source_system, local_id, sop_instance_uid,
         version, media_relative_path, thumbnail_relative_path, media_available)
        VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, 1)
        """,
        (
            inst_prior_key,
            series_prior_key,
            study_prior_key,
            DEMO_IMAGING_SOURCE,
            INSTANCE_PRIOR_LOCAL_ID,
            "1.2.840.syn.prior.key",
            "prior_key_slice.svg",
            "prior_key_thumb.svg",
        ),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_instance
        (instance_key, series_key, study_key, source_system, local_id, sop_instance_uid,
         version, media_relative_path, thumbnail_relative_path, media_available)
        VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, 1)
        """,
        (
            inst_current_key,
            series_current_key,
            study_current_key,
            DEMO_IMAGING_SOURCE,
            INSTANCE_CURRENT_LOCAL_ID,
            "1.2.840.syn.current.key",
            "current_key_slice.svg",
            "current_key_thumb.svg",
        ),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_instance
        (instance_key, series_key, study_key, source_system, local_id, sop_instance_uid,
         version, media_relative_path, thumbnail_relative_path, media_available)
        VALUES (?, ?, ?, ?, ?, ?, 1, NULL, NULL, 0)
        """,
        (
            inst_missing_key,
            series_current_key,
            study_current_key,
            DEMO_IMAGING_SOURCE,
            INSTANCE_MISSING_LOCAL_ID,
            "1.2.840.syn.missing",
        ),
    )

    body = _original_report_body()
    span_start = body.index(CITED_TEXT)
    span_end = span_start + len(CITED_TEXT)

    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_report_revision
        (revision_id, record_id, revision_number, study_key, series_key, instance_key,
         body_text, committed_at, superseded_by)
        VALUES (?, ?, 1, ?, ?, ?, ?, ?, NULL)
        """,
        (
            REPORT_REVISION_V1_ID,
            IMAGING_RECORD_ID,
            study_prior_key,
            series_prior_key,
            inst_prior_key,
            body,
            _utc_iso(event_prior),
        ),
    )

    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_evidence_checkpoint
        (checkpoint_id, patient_id, study_key, report_revision_id, cited_text,
         span_start, span_end, finding_id, evidence_seq)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (
            CHECKPOINT_DEMO_ID,
            patient_id,
            study_prior_key,
            REPORT_REVISION_V1_ID,
            CITED_TEXT,
            span_start,
            span_end,
            "find-nodule-rul-demo",
        ),
    )

    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_annotation
        (annotation_id, instance_key, version, author_actor_id, label, coordinates_json,
         committed_at, superseded_by, pinned_for_review_id)
        VALUES (?, ?, 1, 'care-team-radiologist', 'nodule_rul', ?, ?, ?, ?)
        """,
        (
            ANNOTATION_PRIOR_V1_ID,
            inst_prior_key,
            json.dumps({"x": 320, "y": 160, "r": 18}, ensure_ascii=True),
            _utc_iso(event_prior),
            ANNOTATION_PRIOR_V2_ID,
            review_id,
        ),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_annotation
        (annotation_id, instance_key, version, author_actor_id, label, coordinates_json,
         committed_at, superseded_by, pinned_for_review_id)
        VALUES (?, ?, 2, 'care-team-radiologist', 'nodule_rul_corrected', ?, ?, NULL, NULL)
        """,
        (
            ANNOTATION_PRIOR_V2_ID,
            inst_prior_key,
            json.dumps({"x": 318, "y": 158, "r": 20}, ensure_ascii=True),
            _utc_iso(event_current),
        ),
    )

    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_interpretation
        (interpretation_id, study_key, author_actor_id, body_text, version, committed_at, report_revision_id)
        VALUES (?, ?, 'care-team-radiologist', ?, 1, ?, ?)
        """,
        (
            INTERPRETATION_V1_ID,
            study_current_key,
            "Synthetic specialist read: stable RUL nodule; correlate with index report recommendation.",
            _utc_iso(event_current),
            REPORT_REVISION_V1_ID,
        ),
    )

    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_review_pin
        (pin_id, review_id, report_revision_id, study_version, annotation_version, instance_version, reviewed_at)
        VALUES (?, ?, ?, 1, 1, 1, ?)
        """,
        (REVIEW_PIN_DEMO_ID, review_id, REPORT_REVISION_V1_ID, reviewed_at),
    )

    bindings = [
        imaging_study_binding(
            binding_id="fhir-bind-study-prior",
            patient_id=patient_id,
            study_key=study_prior_key,
            source_system=DEMO_IMAGING_SOURCE,
            fhir_id="ImagingStudy/syn-prior-ct",
        ),
        imaging_study_binding(
            binding_id="fhir-bind-study-current",
            patient_id=patient_id,
            study_key=study_current_key,
            source_system=DEMO_IMAGING_SOURCE,
            fhir_id="ImagingStudy/syn-current-ct",
        ),
        diagnostic_report_binding(
            binding_id="fhir-bind-report-v1",
            patient_id=patient_id,
            report_revision_id=REPORT_REVISION_V1_ID,
            source_system=DEMO_IMAGING_SOURCE,
            fhir_id="DiagnosticReport/syn-ct-chest",
            fhir_version_id="1",
        ),
    ]
    for b in bindings:
        conn.execute(
            """
            INSERT OR REPLACE INTO medx_imaging_fhir_binding
            (binding_id, patient_id, resource_type, fhir_id, fhir_version_id, local_entity_key, source_system)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                b.binding_id,
                b.patient_id,
                b.resource_type,
                b.fhir_id,
                b.fhir_version_id,
                b.local_entity_key,
                b.source_system,
            ),
        )

    return {
        "study_prior_key": study_prior_key,
        "study_current_key": study_current_key,
        "report_revision_v1": REPORT_REVISION_V1_ID,
        "checkpoint_id": CHECKPOINT_DEMO_ID,
        "synthetic_seed": DEMO_SYNTHETIC_SEED,
    }