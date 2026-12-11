"""MX-18 — VRS-keyed evidence history and reinterpretation events."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

import pytest

from src.medical.genomics.constants import PATIENT_GENOMICS_PRIMARY
from src.medical.genomics.normalize import normalize_variant
from src.medical.genomics.seed import seed_genomics_demo_case
from src.medical.genomics.watch_service import GenomicReinterpretationWatchService
from src.medical.genomics import store as genomics_store
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema, reset_connection_cache
from src.medical.workflow.seed_demo import reset_demo_database


@pytest.fixture
def genomics_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db = tmp_path / "medx_genomics_mx18.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    reset_connection_cache()
    reset_demo_database(db_path=db)
    migrate_schema()
    seed_genomics_demo_case(get_medx_workflow_connection())
    yield db


def test_classification_change_emits_one_reinterpretation_event(genomics_db: Path) -> None:
    del genomics_db
    watch = GenomicReinterpretationWatchService()
    watch.ingest_release_fixture("release_v1_baseline.json")
    out = watch.ingest_release_fixture("release_v2_pah_reclass.json")
    conn = get_medx_workflow_connection()
    events = genomics_store.list_reinterpretation_events_for_receipt(conn, out["receipt_id"])
    pah_events = [e for e in events if "000277" in e["variant_key"]]
    assert len(pah_events) == 1
    assert pah_events[0]["review_required"] == 1
    assert out["reinterpretation_events"]
    vrs_id = normalize_variant("NM_000277.2:c.1319G>A").vrs_id
    row = conn.execute(
        "SELECT canonical_hgvs, transcript_id, genome_build FROM medx_genomics_vrs_identity WHERE vrs_id = ?",
        (vrs_id,),
    ).fetchone()
    assert row is not None
    assert row["transcript_id"] == "NM_000277.2"


def test_repeated_release_does_not_duplicate_vrs_reinterpretation_event(genomics_db: Path) -> None:
    del genomics_db
    watch = GenomicReinterpretationWatchService()
    watch.ingest_release_fixture("release_v1_baseline.json")
    first = watch.ingest_release_fixture("release_v2_pah_reclass.json")
    dup = watch.ingest_release_fixture("release_v2_pah_reclass.json")
    assert dup["status"] == "duplicate_receipt"
    conn = get_medx_workflow_connection()
    events = genomics_store.list_reinterpretation_events_for_receipt(conn, first["receipt_id"])
    assert len(events) == 1


def test_no_patient_facing_change_without_genetics_review_sign_off(genomics_db: Path) -> None:
    del genomics_db
    conn = get_medx_workflow_connection()
    body_before = conn.execute(
        "SELECT body_text FROM medx_record WHERE patient_id = ? AND record_type = 'genetic_lab_report'",
        (PATIENT_GENOMICS_PRIMARY,),
    ).fetchone()["body_text"]

    watch = GenomicReinterpretationWatchService()
    watch.ingest_release_fixture("release_v1_baseline.json")
    out = watch.ingest_release_fixture("release_v2_pah_reclass.json")

    body_after = conn.execute(
        "SELECT body_text FROM medx_record WHERE patient_id = ? AND record_type = 'genetic_lab_report'",
        (PATIENT_GENOMICS_PRIMARY,),
    ).fetchone()["body_text"]
    assert body_after == body_before

    reviews = genomics_store.list_review_items_for_patient(conn, PATIENT_GENOMICS_PRIMARY)
    assert reviews
    assert all(r["status"] != "reviewed" for r in reviews)
    assert genomics_store.list_reinterpretation_events_for_receipt(conn, out["receipt_id"])
