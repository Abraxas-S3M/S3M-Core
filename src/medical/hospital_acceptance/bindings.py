"""Per-site authorized patient bindings for hospital acceptance rehearsal."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.hospital_acceptance.site_contract import SiteContract


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class HospitalBindingStore:
    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS hospital_site_binding (
                binding_id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                contract_version TEXT NOT NULL,
                upstream_patient_id TEXT NOT NULL,
                internal_patient_id TEXT NOT NULL,
                authorized_at TEXT NOT NULL,
                synthetic_label TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def authorize_binding(
        self,
        contract: SiteContract,
        *,
        synthetic_label: str,
    ) -> Dict[str, Any]:
        binding_id = f"bind-{contract.site_id}-{uuid.uuid5(uuid.NAMESPACE_URL, contract.site_id).hex[:12]}"
        self._conn.execute(
            """
            INSERT INTO hospital_site_binding
            (binding_id, site_id, tenant_id, contract_version, upstream_patient_id,
             internal_patient_id, authorized_at, synthetic_label)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(binding_id) DO UPDATE SET
                contract_version=excluded.contract_version,
                authorized_at=excluded.authorized_at;
            """,
            (
                binding_id,
                contract.site_id,
                contract.tenant_id,
                contract.contract_version,
                contract.upstream_patient_id,
                contract.internal_patient_id,
                _utc_now(),
                synthetic_label,
            ),
        )
        self._conn.commit()
        return {
            "binding_id": binding_id,
            "site_id": contract.site_id,
            "tenant_id": contract.tenant_id,
            "upstream_patient_id": contract.upstream_patient_id,
            "internal_patient_id": contract.internal_patient_id,
        }

    def list_bindings(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM hospital_site_binding ORDER BY site_id;"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_binding(self, site_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM hospital_site_binding WHERE site_id=?;",
            (site_id,),
        ).fetchone()
        return dict(row) if row else None