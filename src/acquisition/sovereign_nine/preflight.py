"""Sovereign Nine combined acquisition preflight (read-only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.acquisition.sovereign_nine.catalog import (
    SovereignNineCatalog,
    catalog_summary,
    load_catalog,
    validate_destination_policy,
)
from src.acquisition.sovereign_nine.credentials import build_credential_report
from src.acquisition.sovereign_nine.hf_preflight import (
    HfApiClient,
    HfClient,
    UpstreamModelPreflight,
    preflight_catalog_upstream,
)
from src.acquisition.sovereign_nine.lechonk_r2 import lechonk_skip_download_reason, reconcile_le_chonk_r2


@dataclass
class SovereignNinePreflightReport:
    generated_at: str
    destination_policy_ok: bool
    destination_policy_reasons: List[str]
    credentials_ready: bool
    upstream_models: List[Dict[str, Any]] = field(default_factory=list)
    le_chonk_r2: Dict[str, Any] = field(default_factory=dict)
    le_chonk_reconcile_notes: List[str] = field(default_factory=list)
    catalog: Dict[str, Any] = field(default_factory=dict)
    status: str = "BLOCKED"
    ready_for_full_transfer: bool = False
    quarantine_enforced: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "status": self.status,
            "ready_for_full_transfer": self.ready_for_full_transfer,
            "quarantine_enforced": self.quarantine_enforced,
            "destination_policy_ok": self.destination_policy_ok,
            "destination_policy_reasons": list(self.destination_policy_reasons),
            "credentials_ready": self.credentials_ready,
            "catalog": dict(self.catalog),
            "upstream_models": list(self.upstream_models),
            "le_chonk_r2": dict(self.le_chonk_r2),
            "le_chonk_reconcile_notes": list(self.le_chonk_reconcile_notes),
        }


def _upstream_pass(upstream: List[UpstreamModelPreflight]) -> bool:
    return all(row.verified for row in upstream) and len(upstream) == 9


def _full_transfer_ready(
    *,
    destination_ok: bool,
    credentials_ready: bool,
    upstream_ok: bool,
    le_chonk_report: Optional[Dict[str, Any]],
    skip_r2: bool,
) -> bool:
    if not (destination_ok and credentials_ready and upstream_ok):
        return False
    if skip_r2:
        return False
    if le_chonk_report is not None and not le_chonk_report.get("admitted"):
        return False
    return True


def run_sovereign_nine_preflight(
    *,
    catalog_path: str = "configs/sovereign_nine/acquisition_catalog.yaml",
    skip_r2: bool = False,
    hf_client: Optional[HfClient] = None,
    lister_factory: Optional[Any] = None,
) -> SovereignNinePreflightReport:
    catalog: SovereignNineCatalog = load_catalog(catalog_path)
    dest_reasons = validate_destination_policy(catalog)
    gated_any = any(m.gated for m in catalog.models)
    creds = build_credential_report(gated_upstream=gated_any)

    client = hf_client or HfApiClient()
    upstream_rows = preflight_catalog_upstream(catalog, client)

    le_chonk_report: Dict[str, Any] = {}
    lechonk_notes: List[str] = []
    if not skip_r2 and creds.ready:
        try:
            if lister_factory is None:
                from src.integrations.lechonk.r2_acquisition import r2_client_lister_factory

                lister_factory = r2_client_lister_factory()
            lister = lister_factory()
            le_chonk_report = reconcile_le_chonk_r2(lister=lister)
            lechonk_notes = lechonk_skip_download_reason(le_chonk_report)
        except Exception as exc:
            le_chonk_report = {"admitted": False, "error": type(exc).__name__}
            lechonk_notes = [f"le_chonk_r2_list_failed:{type(exc).__name__}"]
    elif skip_r2:
        lechonk_notes = ["r2_inventory_skipped"]
    else:
        lechonk_notes = ["r2_credentials_missing"]

    destination_ok = not dest_reasons
    upstream_ok = _upstream_pass(upstream_rows)
    status = "PASS" if destination_ok and upstream_ok else "BLOCKED"
    ready_transfer = _full_transfer_ready(
        destination_ok=destination_ok,
        credentials_ready=creds.ready,
        upstream_ok=upstream_ok,
        le_chonk_report=le_chonk_report or None,
        skip_r2=skip_r2,
    )

    return SovereignNinePreflightReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        destination_policy_ok=not dest_reasons,
        destination_policy_reasons=dest_reasons,
        credentials_ready=creds.ready,
        upstream_models=[row.to_dict() for row in upstream_rows],
        le_chonk_r2=le_chonk_report,
        le_chonk_reconcile_notes=lechonk_notes,
        catalog=catalog_summary(catalog),
        status=status,
        ready_for_full_transfer=ready_transfer,
        quarantine_enforced=True,
    )