"""Unit tests for MX-03 platform hook scaffolding."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.medical import platform_hooks


@pytest.fixture()
def isolated_platform_dbs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    audit_db = tmp_path / "platform_audit.db"
    notification_db = tmp_path / "platform_notifications.db"
    monkeypatch.setenv("MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("MEDX_PLATFORM_NOTIFICATION_DB", str(notification_db))
    yield audit_db, notification_db


def test_append_audit_hash_chain(isolated_platform_dbs) -> None:
    audit_db, _ = isolated_platform_dbs
    first = platform_hooks.append_audit("genomics", "open_panel", {"case": "syn-1"})
    second = platform_hooks.append_audit("genomics", "close_panel", {"case": "syn-1"})
    assert first != second

    conn = sqlite3.connect(audit_db)
    rows = conn.execute(
        "SELECT prev_hash, row_hash FROM medx_platform_audit ORDER BY recorded_at ASC"
    ).fetchall()
    conn.close()
    assert rows[0][0] == "GENESIS"
    assert rows[1][0] == rows[0][1]


def test_require_consent_decorator_records_audit(isolated_platform_dbs) -> None:
    audit_db, _ = isolated_platform_dbs

    @platform_hooks.require_consent("messaging", "outbound_template")
    def send_message(*, principal=None, patient_ref: str = "pat-1") -> str:
        return "ok"

    assert send_message(principal=type("P", (), {"tenant_id": "tenant-a", "principal_id": "op-1"})(), patient_ref="pat-1") == "ok"
    conn = sqlite3.connect(audit_db)
    count = conn.execute("SELECT COUNT(1) FROM medx_platform_audit WHERE event = 'consent_check'").fetchone()[0]
    conn.close()
    assert count == 1


def test_schedule_notification_persisted(isolated_platform_dbs) -> None:
    _, notification_db = isolated_platform_dbs
    nid = platform_hooks.schedule_notification(
        "urn:medx:synthetic:patient:001",
        "tpl-welcome",
        "2025-01-01T00:00:00Z",
        payload={"channel_hint": "in_app"},
    )
    conn = sqlite3.connect(notification_db)
    row = conn.execute(
        "SELECT notification_id, template_id FROM medx_platform_notifications WHERE notification_id = ?",
        (nid,),
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[1] == "tpl-welcome"
