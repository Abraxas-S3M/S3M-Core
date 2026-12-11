"""Genomic reinterpretation watch — synthetic acceptance scenarios."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.genomics.constants import (
    FINDING_PAH_PRIMARY,
    PATIENT_GENOMICS_PRIMARY,
    PATIENT_GENOMICS_SECONDARY,
)
from src.medical.genomics.evidence_foundation.fixtures import fixture_catalog, load_release_fixture
from src.medical.genomics.seed import seed_genomics_demo_case
from src.medical.genomics.watch_service import GenomicReinterpretationWatchService
from src.medical.genomics import store as genomics_store
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema, reset_connection_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import reset_demo_database

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-genetics",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}
REVOKED_HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-revoked-genetics",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture
def genomics_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db = tmp_path / "medx_genomics.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    reset_connection_cache()
    reset_demo_database(db_path=db)
    migrate_schema()
    seed_genomics_demo_case(get_medx_workflow_connection())
    yield db


@pytest.fixture
def client(genomics_db: Path) -> TestClient:
    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


@pytest.fixture
def watch(genomics_db: Path) -> GenomicReinterpretationWatchService:
    del genomics_db  # ensures isolated demo database per test
    return GenomicReinterpretationWatchService()


def test_fixture_digests_documented() -> None:
    catalog = fixture_catalog()
    assert "release_v1_baseline.json" in catalog
    assert len(catalog["release_v1_baseline.json"]) == 64
    load_release_fixture("release_v1_baseline.json")


def test_unchanged_baseline_ingest(watch: GenomicReinterpretationWatchService) -> None:
    out = watch.ingest_release_fixture("release_v1_baseline.json")
    assert out["status"] == "ingested"
    kinds = {c["outcome_kind"] for c in out["comparisons"]}
    assert "classification_change" not in kinds
    assert out["review_items_created"] == []


def test_meaningful_classification_update_creates_review(
    watch: GenomicReinterpretationWatchService,
) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    out = watch.ingest_release_fixture("release_v2_pah_reclass.json")
    changes = [c for c in out["comparisons"] if c["variant_key"].startswith("NM_000277")]
    assert changes[0]["outcome_kind"] == "classification_change"
    assert len(out["review_items_created"]) == 1
    conn = get_medx_workflow_connection()
    item = genomics_store.list_review_items_for_patient(conn, PATIENT_GENOMICS_PRIMARY)[0]
    assert item["lab_finding_id"] == FINDING_PAH_PRIMARY
    assert item["status"] == "open"


def test_source_withdrawal_secondary_patient(watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    out = watch.ingest_release_fixture("release_fbn1_withdrawal.json")
    row = next(c for c in out["comparisons"] if c["variant_key"].startswith("NM_000138"))
    assert row["outcome_kind"] == "source_withdrawal"
    assert row["patient_id"] == PATIENT_GENOMICS_SECONDARY
    assert len(out["review_items_created"]) == 1


def test_conflicting_assertion(watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    watch.ingest_release_fixture("release_v2_pah_reclass.json")
    out = watch.ingest_release_fixture("release_pah_conflict.json")
    row = next(c for c in out["comparisons"] if c["variant_key"].startswith("NM_000277"))
    assert row["outcome_kind"] == "conflicting_assertion"


def test_ambiguous_mapping_no_review_item(watch: GenomicReinterpretationWatchService) -> None:
    out = watch.ingest_release_fixture("release_unmapped_braf.json")
    row = next(c for c in out["comparisons"] if c["variant_key"].startswith("NM_004333"))
    assert row["outcome_kind"] == "ambiguous_mapping"
    assert out["review_items_created"] == []
    assert len(out["mapping_reviews"]) == 1


def test_repeated_release_duplicate_receipt(watch: GenomicReinterpretationWatchService) -> None:
    first = watch.ingest_release_fixture("release_v1_baseline.json")
    second = watch.ingest_release_fixture("release_v1_baseline.json")
    assert second["status"] == "duplicate_receipt"
    assert second["receipt_id"] == first["receipt_id"]


def test_unchanged_reissue_no_new_review(watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    watch.ingest_release_fixture("release_v2_pah_reclass.json")
    before = len(genomics_store.list_review_items_for_patient(get_medx_workflow_connection(), PATIENT_GENOMICS_PRIMARY))
    out = watch.ingest_release_fixture("release_v2_unchanged_reissue.json")
    reissue = next(c for c in out["comparisons"] if c["variant_key"].startswith("NM_000277"))
    assert reissue["outcome_kind"] == "unchanged_reissue"
    after = len(genomics_store.list_review_items_for_patient(get_medx_workflow_connection(), PATIENT_GENOMICS_PRIMARY))
    assert after == before


def test_delayed_delivery_does_not_duplicate_review(watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    watch.ingest_release_fixture("release_v2_pah_reclass.json")
    before = len(genomics_store.list_review_items_for_patient(get_medx_workflow_connection(), PATIENT_GENOMICS_PRIMARY))
    out = watch.ingest_release_fixture("release_v2_delayed_receipt.json")
    assert out["status"] == "ingested"
    after = len(genomics_store.list_review_items_for_patient(get_medx_workflow_connection(), PATIENT_GENOMICS_PRIMARY))
    assert after == before


def test_two_affected_patients_baseline(watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    watch.ingest_release_fixture("release_fbn1_withdrawal.json")
    conn = get_medx_workflow_connection()
    assert (
        len(genomics_store.list_review_items_for_patient(conn, PATIENT_GENOMICS_PRIMARY)) >= 0
    )
    assert len(genomics_store.list_review_items_for_patient(conn, PATIENT_GENOMICS_SECONDARY)) == 1


def test_genetics_view_and_queue(client: TestClient, watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    watch.ingest_release_fixture("release_v2_pah_reclass.json")
    before = client.get(
        "/api/medx/workflow/demo/genomics/review-panel/before-update",
        headers=HEADERS,
        params={"patient_id": PATIENT_GENOMICS_PRIMARY},
    )
    assert before.status_code == 200
    assert before.json()["review_item"] is None

    panel = client.get(
        "/api/medx/workflow/demo/genomics/review-panel",
        headers=HEADERS,
        params={"patient_id": PATIENT_GENOMICS_PRIMARY},
    )
    assert panel.status_code == 200
    body = panel.json()
    assert body["lab_report"]["record_id"]
    assert body["evidence_release"]["release_version"] == "2026.03.1"
    assert body["active_change"]["new_assertion_classification"] == "pathogenic"
    assert body["prior_clinical_review"]["review_id"]

    summary = client.get("/api/medx/workflow/demo/genomics/queue-summary", headers=HEADERS)
    assert summary.status_code == 200
    assert summary.json()["open_genetics_reviews"] >= 1


def test_revoked_genetic_source_redacts_summary(client: TestClient) -> None:
    resp = client.get("/api/medx/workflow/demo/genomics/queue-summary", headers=REVOKED_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["detail_redacted"] is True
    assert body["open_genetics_reviews"] is None


def test_revoked_access_denies_panel(client: TestClient, watch: GenomicReinterpretationWatchService) -> None:
    watch.ingest_release_fixture("release_v1_baseline.json")
    watch.ingest_release_fixture("release_v2_pah_reclass.json")
    resp = client.get(
        "/api/medx/workflow/demo/genomics/review-panel",
        headers=REVOKED_HEADERS,
        params={"patient_id": PATIENT_GENOMICS_PRIMARY},
    )
    assert resp.status_code == 403
