"""Per-tenant / per-provider spend ledger with daily and monthly budget caps."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Tuple

from src.medical.model_gateway.policy import EgressPolicy, TenantBudgetCaps

_PERIOD_DAY = "day"
_PERIOD_MONTH = "month"


@dataclass(frozen=True)
class BudgetCheckResult:
    allowed: bool
    reason: str = ""
    daily_spent: Decimal = Decimal("0")
    monthly_spent: Decimal = Decimal("0")
    daily_cap: Decimal = Decimal("0")
    monthly_cap: Decimal = Decimal("0")


def _period_key(period: str, now: Optional[datetime] = None) -> str:
    ts = now or datetime.now(timezone.utc)
    if period == _PERIOD_MONTH:
        return ts.strftime("%Y-%m")
    return ts.strftime("%Y-%m-%d")


def ensure_cost_ledger_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_model_gateway_cost_ledger (
            tenant_id TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            period_kind TEXT NOT NULL,
            period_key TEXT NOT NULL,
            cost_usd TEXT NOT NULL DEFAULT '0',
            PRIMARY KEY (tenant_id, provider_id, period_kind, period_key)
        );
        """
    )
    conn.commit()


class MedxModelGatewayCostLedger:
    def __init__(self, conn: sqlite3.Connection, policy: EgressPolicy) -> None:
        ensure_cost_ledger_schema(conn)
        self._conn = conn
        self._policy = policy

    def _spent(self, tenant_id: str, provider_id: str, period_kind: str, period_key: str) -> Decimal:
        row = self._conn.execute(
            """
            SELECT cost_usd FROM medx_model_gateway_cost_ledger
            WHERE tenant_id = ? AND provider_id = ? AND period_kind = ? AND period_key = ?
            """,
            (tenant_id, provider_id, period_kind, period_key),
        ).fetchone()
        if not row:
            return Decimal("0")
        return Decimal(str(row[0]))

    def tenant_totals(self, tenant_id: str, now: Optional[datetime] = None) -> Tuple[Decimal, Decimal]:
        day_key = _period_key(_PERIOD_DAY, now)
        month_key = _period_key(_PERIOD_MONTH, now)
        day = self._conn.execute(
            """
            SELECT COALESCE(SUM(CAST(cost_usd AS REAL)), 0) FROM medx_model_gateway_cost_ledger
            WHERE tenant_id = ? AND period_kind = ? AND period_key = ?
            """,
            (tenant_id, _PERIOD_DAY, day_key),
        ).fetchone()[0]
        month = self._conn.execute(
            """
            SELECT COALESCE(SUM(CAST(cost_usd AS REAL)), 0) FROM medx_model_gateway_cost_ledger
            WHERE tenant_id = ? AND period_kind = ? AND period_key = ?
            """,
            (tenant_id, _PERIOD_MONTH, month_key),
        ).fetchone()[0]
        return Decimal(str(day)), Decimal(str(month))

    def check_budget(
        self,
        tenant_id: str,
        incremental_usd: Decimal = Decimal("0"),
        now: Optional[datetime] = None,
    ) -> BudgetCheckResult:
        caps = self._policy.get_budget_caps(tenant_id)
        daily, monthly = self.tenant_totals(tenant_id, now=now)
        projected_daily = daily + incremental_usd
        projected_monthly = monthly + incremental_usd
        if caps.daily_usd_cap > 0 and projected_daily > caps.daily_usd_cap:
            return BudgetCheckResult(
                allowed=False,
                reason="budget_exceeded",
                daily_spent=daily,
                monthly_spent=monthly,
                daily_cap=caps.daily_usd_cap,
                monthly_cap=caps.monthly_usd_cap,
            )
        if caps.monthly_usd_cap > 0 and projected_monthly > caps.monthly_usd_cap:
            return BudgetCheckResult(
                allowed=False,
                reason="budget_exceeded",
                daily_spent=daily,
                monthly_spent=monthly,
                daily_cap=caps.daily_usd_cap,
                monthly_cap=caps.monthly_usd_cap,
            )
        return BudgetCheckResult(
            allowed=True,
            daily_spent=daily,
            monthly_spent=monthly,
            daily_cap=caps.daily_usd_cap,
            monthly_cap=caps.monthly_usd_cap,
        )

    def record_spend(
        self,
        tenant_id: str,
        provider_id: str,
        cost_usd: Decimal,
        now: Optional[datetime] = None,
    ) -> None:
        if cost_usd <= 0:
            return
        ts = now or datetime.now(timezone.utc)
        for kind in (_PERIOD_DAY, _PERIOD_MONTH):
            key = _period_key(kind, ts)
            existing = self._spent(tenant_id, provider_id, kind, key)
            new_total = existing + cost_usd
            self._conn.execute(
                """
                INSERT INTO medx_model_gateway_cost_ledger
                (tenant_id, provider_id, period_kind, period_key, cost_usd)
                VALUES (?,?,?,?,?)
                ON CONFLICT(tenant_id, provider_id, period_kind, period_key)
                DO UPDATE SET cost_usd = excluded.cost_usd
                """,
                (tenant_id, provider_id, kind, key, str(new_total)),
            )
        self._conn.commit()