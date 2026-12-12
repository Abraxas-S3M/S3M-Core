from src.medical.security_events.models import EmitSecurityEventRequest, SecuritySeverity
from src.medical.security_events.store import SecurityEventStore


def test_hash_chain_detects_tamper(tmp_path, monkeypatch) -> None:
    db = str(tmp_path / "chain.db")
    store = SecurityEventStore(db_path=db)
    store.append(
        EmitSecurityEventRequest(
            category="iam",
            event_class="authentication",
            activity="login_success",
            source_module="test",
            severity=SecuritySeverity.LOW,
        )
    )
    store.append(
        EmitSecurityEventRequest(
            category="iam",
            event_class="authentication",
            activity="login_failure",
            source_module="test",
            severity=SecuritySeverity.MEDIUM,
        )
    )
    ok = store.verify_chain()
    assert ok["ok"] is True
    assert ok["last_seq"] == 2

    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE security_events SET entry_hash = ? WHERE seq = 2",
        ("f" * 64,),
    )
    conn.commit()
    conn.close()

    broken = store.verify_chain()
    assert broken["ok"] is False
    assert any(b["type"] == "entry_hash_mismatch" for b in broken["breaks"])
