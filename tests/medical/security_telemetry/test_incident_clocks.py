from datetime import datetime, timezone

from src.medical.incidents.clocks import build_clocks_and_tasks
from src.medical.incidents.models import IncidentSeverity, OpenIncidentRequest
from src.medical.incidents.service import IncidentService
from src.medical.incidents.store import IncidentStore


def test_gdpr_72h_clock_for_high_severity() -> None:
    discovered = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    clocks, tasks = build_clocks_and_tasks(
        discovered_at=discovered,
        severity=IncidentSeverity.HIGH,
        regime_ids=["gdpr_supervisory_authority"],
        now_fn=lambda: discovered,
    )
    assert clocks
    gdpr = next(c for c in clocks if c.clock_id == "gdpr_dpa_72h")
    assert gdpr.due_at.startswith("2026-01-04T12:00:00")
    assert tasks


def test_incident_service_uses_fake_clock(tmp_path) -> None:
    fixed = datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc)
    svc = IncidentService(
        store=IncidentStore(db_path=str(tmp_path / "inc.db")),
        now_fn=lambda: fixed,
    )
    incident = svc.open_incident(
        OpenIncidentRequest(
            title="Synthetic egress block",
            severity=IncidentSeverity.CRITICAL,
            regime_ids=["fedramp_consolidated_2026"],
            discovered_at=fixed.isoformat(),
        )
    )
    assert incident.clocks
    assert any(c.regime_id == "fedramp_consolidated_2026" for c in incident.clocks)
    assert "DRAFT" in incident.report_draft
