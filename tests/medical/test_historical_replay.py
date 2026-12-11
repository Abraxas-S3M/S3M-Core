"""MEDX persisted case historical replay — synthetic audit scenarios only."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.case.authz import MedxViewerGrants
from src.medical.case.fixtures import CASE_ID, seed_replay_demo_case
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore

client = TestClient(app)


def _fresh_service() -> tuple[MedxCaseStore, MedxCaseReplayService, dict]:
    store = MedxCaseStore(db_path=":memory:")
    meta = seed_replay_demo_case(store)
    return store, MedxCaseReplayService(store), meta


def test_checkpoint_before_first_review_excludes_late_observation() -> None:
    store, replay, meta = _fresh_service()
    cp_id = meta["checkpoint_ids"]["after_first_review"]
    pre_id = meta["checkpoint_ids"]["before_first_review"]
    grants = MedxViewerGrants.from_role("clinician")

    at_review = replay.snapshot_at_checkpoint(cp_id, grants)
    timeline_kinds = [t.get("kind") for t in at_review["chart"]["timeline"]]
    assert "observation" not in timeline_kinds

    current = replay.current_chart(CASE_ID, grants)
    obs = [t for t in current["chart"]["timeline"] if t.get("kind") == "observation"]
    assert obs
    assert obs[0]["observation_id"] == "obs-retro-creat"

    pre = replay.snapshot_at_checkpoint(pre_id, grants)
    assert len(pre["chart"]["clinician_reviews"]) == 0


def test_equal_wall_clock_txns_order_by_txn_serial() -> None:
    store, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("clinician")
    events = store.fetch_events_as_of_current(CASE_ID)
    recon_events = [e for e in events if e.event_type == "reconciliation_decision"]
    rad_events = [e for e in events if e.payload.get("evidence_id") == "ev-radiology"]
    assert recon_events and rad_events
    assert recon_events[0].txn_serial < rad_events[0].txn_serial

    at_close = replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["after_closure"], grants)
    assert "recon-meds" in at_close["chart"]["reconciliations"]
    assert at_close["chart"]["evidence"].get("ev-radiology")


def test_earlier_checkpoint_preserves_reconciliation_before_reversal() -> None:
    store, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("clinician")
    closed_id = meta["checkpoint_ids"]["after_closure"]
    at_close = replay.snapshot_at_checkpoint(closed_id, grants)
    assert "recon-meds" in at_close["chart"]["reconciliations"]

    current = replay.current_chart(CASE_ID, grants)
    assert "recon-meds" not in current["chart"]["reconciliations"]


def test_amendment_and_ownership_visible_at_checkpoints() -> None:
    _, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("clinician")
    first = replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["after_first_review"], grants)
    assert first["chart"]["findings"]["find-glycemic"]["revision_id"] == "find-glycemic-r1"

    transfer = replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["after_ownership_transfer"], grants)
    assert transfer["chart"]["task"]["accountable_owner"] == "dr-beta"
    assert transfer["chart"]["findings"]["find-glycemic"]["revision_id"] == "find-glycemic-r2"

    closed = replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["after_closure"], grants)
    assert closed["chart"]["task"]["status"] == "closed"


def test_revoked_source_redacts_historical_citations() -> None:
    _, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("clinician", revoked_sources=["src-lab"])
    snap = replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["before_first_review"], grants)
    ev = snap["chart"]["evidence"]["ev-hba1c"]
    assert ev.get("redacted") is True


def test_replay_performs_zero_workflow_writes() -> None:
    store, replay, meta = _fresh_service()
    writes_before = store.workflow_write_count
    grants = MedxViewerGrants.from_role("medx_demo")
    replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["after_first_review"], grants)
    replay.compare_checkpoints(
        meta["checkpoint_ids"]["before_first_review"],
        meta["checkpoint_ids"]["after_closure"],
        grants,
    )
    replay.current_chart(CASE_ID, grants)
    assert store.workflow_write_count == writes_before


def test_repeated_reads_are_equivalent() -> None:
    _, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("auditor")
    cp = meta["checkpoint_ids"]["after_first_review"]
    a = replay.snapshot_at_checkpoint(cp, grants)
    b = replay.snapshot_at_checkpoint(cp, grants)
    assert a == b


def test_comparison_links_changes() -> None:
    _, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("clinician")
    cmp_payload = replay.compare_checkpoints(
        meta["checkpoint_ids"]["before_first_review"],
        meta["checkpoint_ids"]["after_ownership_transfer"],
        grants,
    )
    assert cmp_payload["changes"]
    finding_change = next(c for c in cmp_payload["changes"] if c["entity_type"] == "finding")
    assert finding_change["explaining_event_id"]


def test_api_historical_routes() -> None:
    resp = client.get(f"/api/medx/cases/{CASE_ID}/checkpoints", params={"role": "medx_demo"})
    assert resp.status_code == 200
    cps = resp.json()["checkpoints"]
    assert len(cps) >= 5

    cp_id = cps[0]["checkpoint_id"]
    hist = client.get(
        f"/api/medx/cases/{CASE_ID}/history",
        params={"checkpoint_id": cp_id, "role": "clinician"},
    )
    assert hist.status_code == 200
    body = hist.json()
    assert body["mode"] == "historical"
    assert body["workflow_actions_enabled"] is False

    demo = client.get(
        f"/api/medx/cases/{CASE_ID}/history/demo",
        params={"checkpoint_id": cp_id, "role": "medx_demo"},
    )
    assert demo.status_code == 200
    assert "Historical checkpoint" in demo.text


def test_record_handoff_artifacts(tmp_path: Path) -> None:
    _, replay, meta = _fresh_service()
    grants = MedxViewerGrants.from_role("clinician")
    reconstructed = replay.snapshot_at_checkpoint(meta["checkpoint_ids"]["after_first_review"], grants)
    comparison = replay.compare_checkpoints(
        meta["checkpoint_ids"]["after_first_review"],
        meta["checkpoint_ids"]["after_closure"],
        grants,
    )
    handoff = {
        "synthetic_only": True,
        "reconstructed_review": reconstructed,
        "before_after_comparison": comparison,
    }
    # Written to a temp dir: tests must not rewrite tracked docs (it dirtied every agent's working tree).
    out = tmp_path / "HISTORICAL_REPLAY_HANDOFF.json"
    out.write_text(json.dumps(handoff, indent=2, default=str), encoding="utf-8")
    assert out.exists()
