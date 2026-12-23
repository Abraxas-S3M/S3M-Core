"""Sovereign Nine combined acquisition preflight (read-only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.acquisition.sovereign_nine.acquisition_manifest import build_acquisition_manifest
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
from src.acquisition.sovereign_nine.lechonk_integrity import build_lechonk_integrity_plan
from src.acquisition.sovereign_nine.lechonk_r2 import lechonk_skip_download_reason, reconcile_le_chonk_r2
from src.acquisition.sovereign_nine.r2_inventory import inventory_catalog


@dataclass
class SovereignNinePreflightReport:
    generated_at: str
    destination_policy_ok: bool
    destination_policy_reasons: List[str]
    credentials_ready: bool
    upstream_models: List[Dict[str, Any]] = field(default_factory=list)
    r2_inventories: List[Dict[str, Any]] = field(default_factory=list)
    acquisition_manifest: Dict[str, Any] = field(default_factory=dict)
    le_chonk_r2: Dict[str, Any] = field(default_factory=dict)
    le_chonk_integrity_plan: Dict[str, Any] = field(default_factory=dict)
    le_chonk_reconcile_notes: List[str] = field(default_factory=list)
    catalog: Dict[str, Any] = field(default_factory=dict)
    status: str = "BLOCKED"
    ready_for_full_transfer: bool = False
    models_ready_for_transfer: List[str] = field(default_factory=list)
    quarantine_enforced: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "status": self.status,
            "ready_for_full_transfer": self.ready_for_full_transfer,
            "models_ready_for_transfer": list(self.models_ready_for_transfer),
            "quarantine_enforced": self.quarantine_enforced,
            "destination_policy_ok": self.destination_policy_ok,
            "destination_policy_reasons": list(self.destination_policy_reasons),
            "credentials_ready": self.credentials_ready,
            "catalog": dict(self.catalog),
            "upstream_models": list(self.upstream_models),
            "r2_inventories": list(self.r2_inventories),
            "acquisition_manifest": dict(self.acquisition_manifest),
            "le_chonk_r2": dict(self.le_chonk_r2),
            "le_chonk_integrity_plan": dict(self.le_chonk_integrity_plan),
            "le_chonk_reconcile_notes": list(self.le_chonk_reconcile_notes),
        }


def _downloadable_models_ready(
    catalog: SovereignNineCatalog,
    upstream: List[UpstreamModelPreflight],
    credentials_ready: bool,
    destination_ok: bool,
) -> List[str]:
    if not (credentials_ready and destination_ok):
        return []
    by_id = {row.model_id: row for row in upstream}
    ready: List[str] = []
    for entry in catalog.models:
        if not entry.requires_hf_download:
            continue
        row = by_id.get(entry.model_id)
        if row and row.verified:
            ready.append(entry.model_id)
    return ready


def run_sovereign_nine_preflight(
    *,
    catalog_path: str = "configs/sovereign_nine/acquisition_catalog.yaml",
    skip_r2: bool = False,
    hf_client: Optional[HfClient] = None,
    lister_factory: Optional[Any] = None,
    r2_connector: Optional[Any] = None,
) -> SovereignNinePreflightReport:
    catalog: SovereignNineCatalog = load_catalog(catalog_path)
    dest_reasons = validate_destination_policy(catalog)
    gated_any = any(m.gated for m in catalog.models)
    creds = build_credential_report(gated_upstream=gated_any)

    client = hf_client or HfApiClient()
    upstream_rows = preflight_catalog_upstream(catalog, client)

    le_chonk_report: Dict[str, Any] = {}
    lechonk_notes: List[str] = []
    lechonk_plan: Dict[str, Any] = {}
    r2_rows: List[Any] = []

    if not skip_r2 and creds.ready:
        try:
            if lister_factory is None:
                from src.integrations.lechonk.r2_acquisition import r2_client_lister_factory

                lister_factory = r2_client_lister_factory()
            lister = lister_factory()
            le_chonk_report = reconcile_le_chonk_r2(lister=lister)
            lechonk_notes = lechonk_skip_download_reason(le_chonk_report)
            lechonk_plan = build_lechonk_integrity_plan(reconcile_report=le_chonk_report).to_dict()

            if r2_connector is None:
                from src.storage.object_storage import ObjectStorageConnector

                r2_connector = ObjectStorageConnector.from_env()
            r2_rows = inventory_catalog(catalog, r2_connector, upstream_rows)
        except Exception as exc:
            le_chonk_report = {"admitted": False, "error": type(exc).__name__}
            lechonk_notes = [f"r2_inventory_failed:{type(exc).__name__}"]
    elif skip_r2:
        lechonk_notes = ["r2_inventory_skipped"]
    else:
        lechonk_notes = ["r2_credentials_missing"]

    manifest = build_acquisition_manifest(catalog, upstream_rows, r2_rows)

    destination_ok = not dest_reasons
    upstream_ok = all(
        row.verified or row.skip_upstream_weight_enumeration for row in upstream_rows
    ) and len(upstream_rows) == 9
    models_ready = _downloadable_models_ready(
        catalog, upstream_rows, creds.ready, destination_ok
    )
    status = "PASS" if destination_ok and upstream_ok else "BLOCKED"

    return SovereignNinePreflightReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        destination_policy_ok=destination_ok,
        destination_policy_reasons=dest_reasons,
        credentials_ready=creds.ready,
        upstream_models=[row.to_dict() for row in upstream_rows],
        r2_inventories=[row.to_dict() for row in r2_rows],
        acquisition_manifest=manifest.to_dict(),
        le_chonk_r2=le_chonk_report,
        le_chonk_integrity_plan=lechonk_plan,
        le_chonk_reconcile_notes=lechonk_notes,
        catalog=catalog_summary(catalog),
        status=status,
        ready_for_full_transfer=bool(models_ready),
        models_ready_for_transfer=models_ready,
        quarantine_enforced=True,
    )