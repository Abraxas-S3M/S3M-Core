"""Unit tests for MX-03/MX-07 platform hook scaffolding."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi import HTTPException

from src.medical import platform_hooks


@pytest.fixture()
def isolated_platform_dbs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    audit_db = tmp_path / "audit_chain.db"
    consent_db = tmp_path / "consent.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(consent_db))
    platform_hooks.clear_pending_notifications()
    platform_hooks.clear_i18n_cache()
    yield audit_db, consent_db


def test_append_audit_hash_chain(isolated_platform_dbs) -> None:
    audit_db, _ = isolated_platform_dbs
    first = platform_hooks.append_audit("genomics", "open_panel", {"case": "syn-1"})
    second = platform_hooks.append_audit("genomics", "close_panel", {"case": "syn-1"})
    assert first["entry_hash"] != second["entry_hash"]

    conn = sqlite3.connect(audit_db)
    rows = conn.execute(
        "SELECT prev_hash, entry_hash FROM platform_audit ORDER BY seq ASC"
    ).fetchall()
    conn.close()
    assert rows[0][0] == "0" * 64
    assert rows[1][0] == rows[0][1]


def test_grant_consent_allows_decorated_call(isolated_platform_dbs) -> None:
    _, consent_db = isolated_platform_dbs
    platform_hooks.grant_consent(
        tenant_id="tenant-a",
        subject_id="pat-1",
        category="messaging",
        purpose="outbound_template",
    )

    @platform_hooks.require_consent("messaging", "outbound_template")
    def send_message(*, tenant_id: str, subject_id: str) -> str:
        return "ok"

    assert send_message(tenant_id="tenant-a", subject_id="pat-1") == "ok"
    conn = sqlite3.connect(consent_db)
    count = conn.execute("SELECT COUNT(1) FROM consent_grant").fetchone()[0]
    conn.close()
    assert count == 1


def test_require_consent_denies_without_grant(isolated_platform_dbs) -> None:
    _ = isolated_platform_dbs

    @platform_hooks.require_consent("messaging", "outbound_template")
    def send_message(*, tenant_id: str, subject_id: str) -> str:
        return "ok"

    with pytest.raises(HTTPException) as exc:
        send_message(tenant_id="tenant-a", subject_id="pat-1")
    assert exc.value.status_code == 403


def test_schedule_notification_recorded(isolated_platform_dbs) -> None:
    _ = isolated_platform_dbs
    nid = platform_hooks.schedule_notification(
        recipient_ref="urn:medx:synthetic:patient:001",
        template_key="tpl-welcome",
        locale="en",
        payload={"channel_hint": "in_app"},
    )
    pending = platform_hooks.pending_notifications()
    assert any(row["notification_id"] == nid and row["template_key"] == "tpl-welcome" for row in pending)
