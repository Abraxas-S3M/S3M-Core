"""MX-44 — retention dry-run reports and deletion certificate hashing."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.lifecycle.legal_hold import LegalHoldService
from src.medical.lifecycle.retention import PurgeCandidate, RetentionEngine, load_retention_rules


@pytest.fixture()
def retention_engine(tmp_path: Path) -> RetentionEngine:
    holds = LegalHoldService(db_path=tmp_path / "holds.db")
    return RetentionEngine(hold_service=holds)


def test_retention_rules_mark_counsel_review() -> None:
    rules = load_retention_rules()
    clinical = rules["clinical_record_min"]
    assert clinical.confirm_with_counsel is True
    assert clinical.min_retention_days >= 2190


def test_dry_run_skips_legal_hold(retention_engine: RetentionEngine, tmp_path: Path) -> None:
    holds = LegalHoldService(db_path=tmp_path / "holds2.db")
    holds.place_hold(tenant_id="t1", patient_id="p1", reason="litigation")
    engine = RetentionEngine(hold_service=holds)
    candidates = [
        PurgeCandidate("telehealth", "rec-1", "t1", "p1", "expired"),
        PurgeCandidate("telehealth", "rec-2", "t1", "p2", "expired"),
    ]
    report = engine.run_purge("telehealth", candidates, dry_run=True)
    assert report.skipped_legal_hold == 1
    assert report.eligible == 1
    assert report.deletion_certificate_hash


def test_open_food_facts_never_persist_rule() -> None:
    engine = RetentionEngine()
    report = engine.run_purge(
        "open_food_facts",
        [PurgeCandidate("open_food_facts", "x", None, None, "write_attempt")],
        dry_run=True,
    )
    assert report.eligible == 0
