"""Load and validate the Sovereign Nine acquisition catalog."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

_DEFAULT_CATALOG = Path("configs/sovereign_nine/acquisition_catalog.yaml")

_REQUIRED_MODEL_IDS = frozenset(
    {
        "mistral_large_4_le_chonk",
        "k_exaone_2",
        "mistral_large_3",
        "nemotron_3_ultra",
        "snowflake_arctic",
        "grok_1",
        "nemotron_3_super",
        "mistral_small_4",
        "gpt_oss_120b",
    }
)

# Approximate aggregate total parameters across the nine core families (~4.175T).
_TARGET_AGGREGATE_PARAMETERS_B = 4_175.0


@dataclass(frozen=True)
class LeChonkR2Variant:
    variant_tag: str
    upstream_repo: str
    existing_r2_prefix: str
    native_precision: str


@dataclass(frozen=True)
class SovereignNineModelEntry:
    model_id: str
    display_name: str
    publisher: str
    parameters_total: str
    parameters_active: str
    upstream_repo: str
    native_precision: str
    acquisition_mode: str
    gated: bool
    expected_license: str
    r2_slug: str
    pinned_source_revision: str
    checkpoint_layout_hint: str
    quarantine_prefix: str
    existing_r2_prefix: str
    skip_download_when_r2_complete: bool
    manifest_path: str
    required_supporting_files: Tuple[str, ...] = ()
    expected_weight_shard_count: int = 0
    r2_variants: Tuple[LeChonkR2Variant, ...] = ()
    checkpoint_adapter: str = ""

    @property
    def destination_prefix(self) -> str:
        return self.existing_r2_prefix or self.quarantine_prefix

    @property
    def requires_hf_download(self) -> bool:
        return self.acquisition_mode == "hf_download"

    @property
    def metadata_preflight_only(self) -> bool:
        return self.acquisition_mode == "metadata_preflight"

    @property
    def integrity_only(self) -> bool:
        return self.acquisition_mode == "existing_r2_integrity"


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


def _quarantine_prefix(root_prefix: str, r2_slug: str) -> str:
    return _norm_prefix(f"{root_prefix.rstrip('/')}/01-quarantine-original/{r2_slug}")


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
        model_id = str(row.get("model_id") or "").strip()
        r2_slug = str(row.get("r2_slug") or model_id.replace("_", "-")).strip()
        mode = str(row.get("acquisition_mode") or "hf_download").strip()
        variants_raw = row.get("r2_variants") or []
        variants: List[LeChonkR2Variant] = []
        for vr in variants_raw:
            if not isinstance(vr, dict):
                continue
            variants.append(
                LeChonkR2Variant(
                    variant_tag=str(vr.get("variant_tag") or "").strip(),
                    upstream_repo=str(vr.get("upstream_repo") or "").strip(),
                    existing_r2_prefix=_norm_prefix(str(vr.get("existing_r2_prefix") or "")),
                    native_precision=str(vr.get("native_precision") or "").strip(),
                )
            )
        models.append(
            SovereignNineModelEntry(
                model_id=model_id,
                display_name=str(row.get("display_name") or "").strip(),
                publisher=str(row.get("publisher") or "").strip(),
                parameters_total=str(row.get("parameters_total") or "").strip(),
                parameters_active=str(row.get("parameters_active") or "").strip(),
                upstream_repo=str(row.get("upstream_repo") or "").strip(),
                native_precision=str(row.get("native_precision") or "").strip(),
                acquisition_mode=mode,
                gated=bool(row.get("gated")),
                expected_license=str(row.get("expected_license") or "").strip().lower(),
                r2_slug=r2_slug,
                pinned_source_revision=str(row.get("pinned_source_revision") or "").strip(),
                checkpoint_layout_hint=str(row.get("checkpoint_layout_hint") or row.get("native_precision") or "native").strip(),
                quarantine_prefix=_quarantine_prefix(root_prefix, r2_slug),
                existing_r2_prefix=_norm_prefix(str(row.get("existing_r2_prefix") or "")),
                skip_download_when_r2_complete=bool(row.get("skip_download_when_r2_complete")),
                manifest_path=str(row.get("manifest_path") or "").strip(),
                required_supporting_files=tuple(
                    str(x).strip() for x in (row.get("required_supporting_files") or []) if str(x).strip()
                ),
                expected_weight_shard_count=int(row.get("expected_weight_shard_count") or 0),
                r2_variants=tuple(variants),
                checkpoint_adapter=str(row.get("checkpoint_adapter") or "").strip(),
            )
        )

    if len(models) != 9:
        raise ValueError(f"sovereign nine catalog must define exactly 9 models, found {len(models)}")
    ids = {m.model_id for m in models}
    if ids != _REQUIRED_MODEL_IDS:
        missing = sorted(_REQUIRED_MODEL_IDS - ids)
        extra = sorted(ids - _REQUIRED_MODEL_IDS)
        raise ValueError(f"catalog model_id mismatch missing={missing} extra={extra}")

    priority = [str(x) for x in root.get("transfer_priority") or []]
    if sorted(priority) != sorted(_REQUIRED_MODEL_IDS):
        raise ValueError("transfer_priority must list each sovereign nine model_id exactly once")

    return SovereignNineCatalog(
        version=int(root.get("version") or 0),
        stage=str(root.get("stage") or ""),
        bucket=bucket,
        root_prefix=root_prefix,
        forbidden_destination_names=forbidden,
        transfer_priority=priority,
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

    quarantine_root = f"{catalog.root_prefix.rstrip('/')}/01-quarantine-original/"
    for entry in catalog.models:
        dest = entry.destination_prefix.lower()
        for forbidden in catalog.forbidden_destination_names:
            if forbidden and forbidden in dest:
                reasons.append(f"forbidden_prefix_token:{entry.model_id}:{forbidden}")
        if entry.requires_hf_download:
            if not entry.quarantine_prefix.startswith(quarantine_root):
                reasons.append(
                    f"quarantine_prefix_outside_shared_tree:{entry.model_id}:{entry.quarantine_prefix}"
                )
        if entry.integrity_only and not entry.existing_r2_prefix:
            reasons.append(f"le_chonk_missing_existing_r2_prefix:{entry.model_id}")
    return reasons


def _parse_parameters_billions(label: str) -> float:
    """Parse catalog strings like ~675B or ~1.05T into billions of parameters."""
    text = (label or "").strip().lower().replace("~", "").replace(",", "")
    if not text:
        return 0.0
    if text.endswith("t"):
        return float(text[:-1]) * 1_000.0
    if text.endswith("b"):
        return float(text[:-1])
    return 0.0


def aggregate_parameters_billions(catalog: SovereignNineCatalog) -> float:
    return sum(_parse_parameters_billions(m.parameters_total) for m in catalog.models)


def catalog_summary(catalog: SovereignNineCatalog) -> Dict[str, Any]:
    return {
        "version": catalog.version,
        "stage": catalog.stage,
        "bucket": catalog.bucket,
        "root_prefix": catalog.root_prefix,
        "model_count": len(catalog.models),
        "transfer_priority": list(catalog.transfer_priority),
        "aggregate_parameters_billions": round(aggregate_parameters_billions(catalog), 1),
        "target_aggregate_parameters_billions": _TARGET_AGGREGATE_PARAMETERS_B,
    }


def manifest_prefixes(catalog: SovereignNineCatalog) -> Tuple[str, str, str]:
    """Return (manifests, security_reports, approved) prefixes under root."""
    root = catalog.root_prefix.rstrip("/")
    return (
        f"{root}/00-manifests/",
        f"{root}/02-security-reports/",
        f"{root}/03-approved/",
    )