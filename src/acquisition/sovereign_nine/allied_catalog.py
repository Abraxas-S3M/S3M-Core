"""Allied model catalog — preserved vault assets outside the Sovereign Nine core."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import yaml

from src.acquisition.sovereign_nine.catalog import SovereignNineModelEntry, _norm_prefix, _quarantine_prefix

_DEFAULT_ALLIED = Path("configs/sovereign_nine/allied_models_catalog.yaml")

_ALLIED_MODEL_IDS = frozenset(
    {
        "devstral_2",
        "llama_4_maverick",
        "muse_spark_open",
    }
)


@dataclass(frozen=True)
class AlliedModelsCatalog:
    version: int
    stage: str
    bucket: str
    root_prefix: str
    forbidden_destination_names: Sequence[str]
    models: Sequence[SovereignNineModelEntry]

    def model_by_id(self, model_id: str) -> Optional[SovereignNineModelEntry]:
        for entry in self.models:
            if entry.model_id == model_id:
                return entry
        return None


def _entry_from_row(row: Dict[str, Any], *, root_prefix: str) -> SovereignNineModelEntry:
    from src.acquisition.sovereign_nine.catalog import LeChonkR2Variant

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
    return SovereignNineModelEntry(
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


def load_allied_catalog(path: str | Path = _DEFAULT_ALLIED) -> AlliedModelsCatalog:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    root = doc.get("sovereign_nine_allied_models") or {}
    if not isinstance(root, dict):
        raise ValueError("invalid sovereign_nine_allied_models catalog root")

    bucket = str(root.get("bucket") or "").strip()
    root_prefix = _norm_prefix(str(root.get("root_prefix") or ""))
    forbidden = [str(x).strip().lower() for x in root.get("forbidden_destination_names") or []]

    models: List[SovereignNineModelEntry] = []
    for row in root.get("models") or []:
        if isinstance(row, dict):
            models.append(_entry_from_row(row, root_prefix=root_prefix))

    ids = {m.model_id for m in models}
    if ids != _ALLIED_MODEL_IDS:
        missing = sorted(_ALLIED_MODEL_IDS - ids)
        extra = sorted(ids - _ALLIED_MODEL_IDS)
        raise ValueError(f"allied catalog model_id mismatch missing={missing} extra={extra}")

    return AlliedModelsCatalog(
        version=int(root.get("version") or 0),
        stage=str(root.get("stage") or ""),
        bucket=bucket,
        root_prefix=root_prefix,
        forbidden_destination_names=forbidden,
        models=models,
    )