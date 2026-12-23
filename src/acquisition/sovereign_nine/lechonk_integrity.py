"""Bandwidth-efficient Le Chonk integrity verification design (read-only by default)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.acquisition.sovereign_nine.admission_states import AcquisitionAdmissionState


@dataclass
class LeChonkIntegrityPlan:
    """Procedure to verify R2 bytes without re-downloading weights from Hugging Face."""

    model_id: str
    variants: List[Dict[str, Any]] = field(default_factory=list)
    steps: List[str] = field(default_factory=list)
    admission_state: AcquisitionAdmissionState = AcquisitionAdmissionState.TRANSFER_COMPLETE
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "variants": list(self.variants),
            "steps": list(self.steps),
            "admission_state": self.admission_state.value,
            "notes": list(self.notes),
        }


def build_lechonk_integrity_plan(
    *,
    reconcile_report: Mapping[str, Any],
) -> LeChonkIntegrityPlan:
    """Document streaming verification — metadata match alone is not inference approval."""
    steps = [
        "Confirm pinned source_revision per variant matches configs/model_manifests/mistral_large_4.yaml.",
        "List R2 objects under mistral-le-chonk/01-quarantine-original/{fp8,nvfp4}/ without downloading shards.",
        "Compare object count and size_bytes against pinned shard inventory JSON (inventory_ref files).",
        "For each inventory row with expected_sha256, stream-read the R2 object in fixed 8–32 MiB chunks "
        "and compute SHA-256 (never load full shard into RAM; never use multipart ETag as SHA-256).",
        "Optionally spot-check 1/N shards per variant when bandwidth budget is constrained.",
        "Record per-object verification in s3m-core-models/00-manifests/le-chonk-integrity-{timestamp}.json.",
        "Keep admission_state at TRANSFER_COMPLETE until byte-level verification passes, then INTEGRITY_VERIFIED.",
        "Do not set SECURITY_APPROVED or READY_FOR_INFERENCE until separate GPU and security gates pass.",
    ]
    variants = [v for v in (reconcile_report.get("variants") or []) if isinstance(v, dict)]
    admitted_inventory = bool(reconcile_report.get("admitted"))
    state = (
        AcquisitionAdmissionState.TRANSFER_COMPLETE
        if admitted_inventory
        else AcquisitionAdmissionState.BLOCKED
    )
    notes = [
        "inventory_metadata_match_does_not_imply_byte_verified",
        "preserve_existing_fp8_and_nvfp4_prefixes",
        "no_hf_redownload_when_counts_match",
    ]
    if not admitted_inventory:
        notes.append("r2_metadata_reconcile_incomplete")
    return LeChonkIntegrityPlan(
        model_id="mistral_large_4_le_chonk",
        variants=list(variants),
        steps=steps,
        admission_state=state,
        notes=notes,
    )