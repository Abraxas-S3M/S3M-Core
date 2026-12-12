"""MX-45 — change-request workflow end to end with synthetic evaluation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.medical.ai_change_control.models import ChangeRequestCreate
from src.medical.ai_change_control.service import AiChangeControlService
from src.medical.ai_change_control.store import AiChangeControlStore
from src.medical.registry import MedxModelRegistry
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def change_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "change.db"
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    reset_connection_cache()
    sqlite3.connect(str(db)).close()
    yield db
    reset_connection_cache()


def _admin() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="site-policy-operator",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.POLICY_ADMIN}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )


def test_change_workflow_applies_new_lock(change_db: Path) -> None:
    svc = AiChangeControlService(store=AiChangeControlStore(db_path=change_db))
    proposed = svc.propose(
        principal=_admin(),
        body=ChangeRequestCreate(
            kind="model_version",
            target_ref="configs/model_manifests/medgemma_2_e4b.yaml",
            description="Synthetic engineering lock refresh for MX-45 test.",
            manifest_path="configs/model_manifests/medgemma_2_e4b.yaml",
        ),
    )
    evaluated = svc.run_evaluation(principal=_admin(), change_id=proposed.change_id)
    assert evaluated.status == "eval_passed"
    approved = svc.approve(principal=_admin(), change_id=proposed.change_id)
    assert approved.status == "approved"
    applied = svc.apply(principal=_admin(), change_id=proposed.change_id)
    assert applied.status == "applied"
    from src.medical.model_version_lock import get_version_lock_store

    lock = get_version_lock_store().active.get("medgemma_2_e4b")
    assert lock is not None
