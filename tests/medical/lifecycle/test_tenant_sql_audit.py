"""MX-44 — static tenant filter audit for MEDX store SQL."""

from __future__ import annotations

from pathlib import Path

from src.medical.lifecycle.tenant_sql_audit import audit_store_sql_sources


def test_auditor_flags_missing_tenant_filter(tmp_path: Path) -> None:
    snippet = tmp_path / "fake_store.py"
    snippet.write_text(
        'SQL = """SELECT * FROM patient_visits WHERE visit_id = ?"""\n',
        encoding="utf-8",
    )
    findings = audit_store_sql_sources(medical_src=tmp_path)
    assert any(f.table == "patient_visits" for f in findings)


def test_auditor_allows_tenant_scoped_select(tmp_path: Path) -> None:
    snippet = tmp_path / "store.py"
    snippet.write_text(
        'SQL = """SELECT * FROM patient_visits WHERE tenant_id = ? AND visit_id = ?"""\n',
        encoding="utf-8",
    )
    findings = audit_store_sql_sources(medical_src=tmp_path)
    assert not findings


def test_lifecycle_store_modules_audit_baseline() -> None:
    """Lifecycle-managed SQLite modules must tenant-scope patient SELECTs."""
    from src.medical.lifecycle.inventory import repo_root

    root = repo_root() / "src" / "medical" / "lifecycle"
    findings = audit_store_sql_sources(medical_src=root)
    assert not findings
