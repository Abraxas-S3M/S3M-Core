"""MX-44 — runtime tenant isolation on a shared scheduling store."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from src.medical.scheduling.models import ScheduleRecord
from src.medical.scheduling.service import SchedulingService
from src.medical.scheduling.store import SchedulingStore


def _schedule_ids_for_tenant(store: SchedulingStore, tenant_id: str) -> set[str]:
    with store._conn() as conn:
        rows = conn.execute(
            "SELECT schedule_id FROM schedule_row WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchall()
    return {str(r[0]) for r in rows}


def test_shared_db_two_tenants_isolated(tmp_path: Path) -> None:
    db_path = str(tmp_path / "shared.db")
    store = SchedulingStore(db_path=db_path)
    svc = SchedulingService(store=store)

    alpha = ScheduleRecord(
        schedule_id=f"sched-{uuid4().hex[:8]}",
        tenant_id="tenant-alpha",
        practitioner_id="pract-a",
    )
    bravo = ScheduleRecord(
        schedule_id=f"sched-{uuid4().hex[:8]}",
        tenant_id="tenant-bravo",
        practitioner_id="pract-b",
    )
    svc.create_schedule(alpha)
    svc.create_schedule(bravo)

    alpha_ids = _schedule_ids_for_tenant(store, "tenant-alpha")
    bravo_ids = _schedule_ids_for_tenant(store, "tenant-bravo")
    assert alpha.schedule_id in alpha_ids
    assert bravo.schedule_id in bravo_ids
    assert alpha.schedule_id not in bravo_ids
    assert bravo.schedule_id not in alpha_ids
