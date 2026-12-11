"""Isolated reports store for MX-13 tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from src.medical.platform_hooks import clear_i18n_cache, reset_audit_chain_for_tests
from src.medical.reports.service import ReportsService, reset_reports_service_cache
from src.medical.reports.store import ReportsStore


@pytest.fixture()
def reports_env(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[ReportsService]:
    monkeypatch.setenv("S3M_MEDX_REPORTS_DB", ":memory:")
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(tmp_path / "lifecycle.db"))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    reset_reports_service_cache()
    reset_audit_chain_for_tests()
    clear_i18n_cache()
    from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
    from tests.medical._mx13_consent import seed_clinician_care_coordination

    reset_access_lifecycle_cache()
    seed_clinician_care_coordination(
        db_path=str(tmp_path / "lifecycle.db"),
        patient_refs=("syn-patient-rpt-1", "syn-patient-rpt-2"),
    )
    svc = ReportsService(store=ReportsStore(":memory:"))
    yield svc
    reset_reports_service_cache()
    clear_i18n_cache()
