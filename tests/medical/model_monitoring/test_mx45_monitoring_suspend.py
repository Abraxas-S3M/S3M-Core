"""MX-45 — threshold breach auto-suspends route until human re-enable."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.medical.model_monitoring.config import clear_model_monitoring_config_cache
from src.medical.model_monitoring.models import ReenableRouteRequest
from src.medical.model_monitoring.service import ModelMonitoringService
from src.medical.model_monitoring.store import ModelMonitoringStore
from src.medical.model_monitoring import suspension as suspension_mod
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def monitoring_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "monitor.db"
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    reset_connection_cache()
    sqlite3.connect(str(db)).close()
    clear_model_monitoring_config_cache()
    cfg = tmp_path / "model_monitoring.yaml"
    cfg.write_text(
        """
metrics:
  abstention_rate_max: 0.10
  citation_failure_rate_max: 0.10
  clinician_reject_rate_max: 0.10
  latency_p95_ms_max: 1000
  min_samples_before_enforce: 3
drift:
  population_stability_index_max: 0.01
alerting:
  auto_suspend_on_breach: true
synthetic_reference_profile:
  cohort_counts:
    age_band:
      "18-39": 0.9
      "40-64": 0.1
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("S3M_MEDX_MODEL_MONITORING_CONFIG", str(cfg))
    from src.medical.model_monitoring import config as cfg_mod

    monkeypatch.setattr(cfg_mod, "_DEFAULT_PATH", cfg)
    clear_model_monitoring_config_cache()
    cfg_mod.load_model_monitoring_config.cache_clear()  # type: ignore[attr-defined]
    yield db
    reset_connection_cache()


def _admin() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="site-policy-operator",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.POLICY_ADMIN, MedxCapability.READ}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )


def test_auto_suspend_and_human_reenable(monitoring_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = ModelMonitoringStore(db_path=monitoring_db)
    svc = ModelMonitoringService(store=store)
    monkeypatch.setattr(suspension_mod, "get_model_monitoring_store", lambda: store)
    model_id = "medgemma_2_e4b"
    for _ in range(3):
        svc.ingest_gateway_observation(
            model_id=model_id,
            task_id="synthetic",
            decision="abstained",
            reason="citation_mismatch",
            latency_ms=50,
            input_tokens=100,
            age_band="65+",
        )
    assert store.get_suspension(model_id).suspended
    state = svc.reenable_route(
        principal=_admin(),
        model_id=model_id,
        body=ReenableRouteRequest(reason="engineering rehearsal after manual review"),
    )
    assert state.suspended is False
    assert not store.get_suspension(model_id).suspended
