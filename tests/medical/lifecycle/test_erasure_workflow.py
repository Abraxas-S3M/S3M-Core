"""MX-44 — erasure requests honour hold and clinical retention."""

from __future__ import annotations

from pathlib import Path

from src.medical.lifecycle.erasure import ErasureOutcome
from src.medical.lifecycle.erasure import ErasureWorkflowService
from src.medical.lifecycle.legal_hold import LegalHoldService


def test_erasure_restricts_when_retention_applies(tmp_path: Path) -> None:
    svc = ErasureWorkflowService(db_path=tmp_path / "erasure.db")
    req = svc.submit_request(tenant_id="t1", patient_id="p1", requested_by="operator")
    resolved = svc.resolve_request(req.request_id)
    assert resolved.outcome == ErasureOutcome.RESTRICTED.value
    assert "restricted" in resolved.explanation.lower()
    assert svc.is_processing_restricted(tenant_id="t1", patient_id="p1")


def test_erasure_blocked_by_legal_hold(tmp_path: Path) -> None:
    holds = LegalHoldService(db_path=tmp_path / "holds.db")
    holds.place_hold(tenant_id="t1", patient_id="p1", reason="hold")
    svc = ErasureWorkflowService(
        db_path=tmp_path / "erasure.db",
        hold_service=holds,
    )
    req = svc.submit_request(tenant_id="t1", patient_id="p1", requested_by="operator")
    resolved = svc.resolve_request(req.request_id)
    assert resolved.outcome == ErasureOutcome.BLOCKED_HOLD.value
