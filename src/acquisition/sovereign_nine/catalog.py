"""Load and validate the Sovereign Nine acquisition catalog."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import yaml

_DEFAULT_CATALOG = Path("configs/sovereign_nine/acquisition_catalog.yaml")


@dataclass(frozen=True)
class SovereignNineModelEntry:
    model_id: str
    display_name: str
    upstream_repo: str
    quarantine_prefix: str
    existing_r2_prefix: str
    skip_download_when_r2_complete: bool
    gated: bool
    expected_license: str
    manifest_path: str
    variant_tag: str

    @property
    def destination_prefix(self) -> str:
        return self.existing_r2_prefix or self.quarantine_prefix


@dataclass(frozen=True)
class SovereignNineCatalog:
    version: int
    stage: str
    bucket: str
    root_prefix: str
    forbidden_destination_names: Sequence[str]
    transfer_priority: Sequence[str]
    models: Sequence[SovereignNineModelEntry]

    def model_by_id(self, model_id: str) -> Optional[SovereignNineModelEntry]:
        for entry in self.models:
            if entry.model_id == model_id:
                return entry
        return None


def _norm_prefix(value: str) -> str:
    p = (value or "").strip().strip("/")
    return f"{p}/" if p else ""


def load_catalog(path: str | Path = _DEFAULT_CATALOG) -> SovereignNineCatalog:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    root = doc.get("sovereign_nine_acquisition") or {}
    if not isinstance(root, dict):
        raise ValueError("invalid sovereign_nine_acquisition catalog root")

    bucket = str(root.get("bucket") or "").strip()
    root_prefix = _norm_prefix(str(root.get("root_prefix") or ""))
    forbidden = [str(x).strip().lower() for x in root.get("forbidden_destination_names") or []]

    models_raw = root.get("models") or []
    models: List[SovereignNineModelEntry] = []
    for row in models_raw:
        if not isinstance(row, dict):
            continue
        models.append(
            SovereignNineModelEntry(
                model_id=str(row.get("model_id") or "").strip(),
                display_name=str(row.get("display_name") or "").strip(),
                upstream_repo=str(row.get("upstream_repo") or "").strip(),
                quarantine_prefix=_norm_prefix(str(row.get("quarantine_prefix") or "")),
                existing_r2_prefix=_norm_prefix(str(row.get("existing_r2_prefix") or "")),
                skip_download_when_r2_complete=bool(row.get("skip_download_when_r2_complete")),
                gated=bool(row.get("gated")),
                expected_license=str(row.get("expected_license") or "").strip().lower(),
                manifest_path=str(row.get("manifest_path") or "").strip(),
                variant_tag=str(row.get("variant_tag") or "").strip(),
            )
        )

    if len(models) != 9:
        raise ValueError(f"sovereign nine catalog must define exactly 9 models, found {len(models)}")

    return SovereignNineCatalog(
        version=int(root.get("version") or 0),
        stage=str(root.get("stage") or ""),
        bucket=bucket,
        root_prefix=root_prefix,
        forbidden_destination_names=forbidden,
        transfer_priority=[str(x) for x in root.get("transfer_priority") or []],
        models=models,
    )


def validate_destination_policy(catalog: SovereignNineCatalog) -> List[str]:
    """Return human-readable violations (empty list => PASS for policy)."""
    reasons: List[str] = []
    if catalog.bucket.lower() != "s3m-vault":
        reasons.append(f"bucket_must_be_s3m_vault:got={catalog.bucket}")
    if catalog.root_prefix != "s3m-core-models/":
        reasons.append(f"root_prefix_must_be_s3m_core_models:got={catalog.root_prefix}")

    bucket_lower = catalog.bucket.lower()
    for forbidden in catalog.forbidden_destination_names:
        if forbidden and forbidden in bucket_lower:
            reasons.append(f"forbidden_bucket_token:{forbidden}")

    for entry in catalog.models:
        dest = entry.destination_prefix.lower()
        for forbidden in catalog.forbidden_destination_names:
            if forbidden and forbidden in dest:
                reasons.append(f"forbidden_prefix_token:{entry.model_id}:{forbidden}")
        if entry.quarantine_prefix and not entry.existing_r2_prefix:
            if not entry.quarantine_prefix.startswith(catalog.root_prefix):
                reasons.append(
                    f"quarantine_prefix_outside_root:{entry.model_id}:{entry.quarantine_prefix}"
                )
    return reasons


def catalog_summary(catalog: SovereignNineCatalog) -> Dict[str, Any]:
    return {
        "version": catalog.version,
        "stage": catalog.stage,
        "bucket": catalog.bucket,
        "root_prefix": catalog.root_prefix,
        "model_count": len(catalog.models),
        "transfer_priority": list(catalog.transfer_priority),
    }