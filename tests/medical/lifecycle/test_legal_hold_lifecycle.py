"""MX-44 — legal hold placement, release, and purge interaction."""

from __future__ import annotations

from pathlib import Path

from src.medical.lifecycle.legal_hold import LegalHoldService
from src.medical.lifecycle.retention import PurgeCandidate, RetentionEngine


def test_hold_blocks_purge_for_patient(tmp_path: Path) -> None:
    holds = LegalHoldService(db_path=tmp_path / "holds.db")
    hold = holds.place_hold(tenant_id="tenant-a", patient_id="pat-1", reason="synthetic hold")
    assert hold.active is True
    engine = RetentionEngine(hold_service=holds)
    report = engine.evaluate_candidates(
        "telehealth",
        [PurgeCandidate("telehealth", "r1", "tenant-a", "pat-1", "eligible")],
    )
    assert report.skipped_legal_hold == 1
    assert report.eligible == 0
    holds.release_hold(hold.hold_id)
    report2 = engine.evaluate_candidates(
        "telehealth",
        [PurgeCandidate("telehealth", "r1", "tenant-a", "pat-1", "eligible")],
    )
    assert report2.eligible == 1
