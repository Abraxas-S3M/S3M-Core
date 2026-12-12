from src.medical.security_events.models import (
    EmitSecurityEventRequest,
    SecurityOutcome,
    SecuritySeverity,
)
from src.medical.security_events.siem.exporter import SiemExporter, reset_captured_exports
from src.medical.security_events.siem.formats import to_cef, to_syslog_rfc5424
from src.medical.security_events.store import SecurityEventStore


def test_fake_siem_receives_cef_syslog_and_https(tmp_path) -> None:
    store = SecurityEventStore(db_path=str(tmp_path / "events.db"))
    reset_captured_exports()
    exporter = SiemExporter(profile="synthetic_lab")
    record = store.append(
        EmitSecurityEventRequest(
            category="iam",
            event_class="authentication",
            activity="login_failure",
            source_module="identity",
            actor_id="actor-a",
            tenant_id="synthetic-tenant",
            outcome=SecurityOutcome.FAILURE,
            severity=SecuritySeverity.MEDIUM,
        )
    )
    exporter.export_event(record)
    from src.medical.security_events.siem.exporter import captured_exports

    items = captured_exports()
    assert len(items) == 1
    item = items[0]
    assert item["seq"] == record.seq
    assert item["chain_hash"] == record.entry_hash
    assert item["cef"].startswith("CEF:")
    assert "login_failure" in item["cef"]
    assert to_cef(record) == item["cef"]
    assert "medx-security" in item["syslog_rfc5424"]
    assert "login_failure" in to_syslog_rfc5424(record)
    assert "event" in item["https_ocsf"] or "activity_name" in item["https_ocsf"]
