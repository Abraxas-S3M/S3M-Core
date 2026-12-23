"""Orchestrate resumable HF→R2 transfers for one catalog model."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, load_catalog
from src.acquisition.sovereign_nine.hf_preflight import HfApiClient, preflight_upstream_model
from src.acquisition.sovereign_nine.transfer.hf_stream import stream_hf_file
from src.acquisition.sovereign_nine.transfer.journal import TransferFileState, TransferJournal
from src.acquisition.sovereign_nine.transfer.streaming_r2 import multipart_upload_stream


@dataclass
class TransferRunConfig:
    model_id: str
    journal_path: Path
    part_size_mb: int = 32
    chunk_size_mb: int = 8
    max_retries: int = 4
    verify_readback: bool = True
    dry_run: bool = False


def _retry_backoff(attempt: int) -> float:
    return min(60.0, 2.0**attempt)


def run_model_transfer(
    config: TransferRunConfig,
    *,
    catalog_path: str = "configs/sovereign_nine/acquisition_catalog.yaml",
    connector: Optional[Any] = None,
    hf_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Transfer one model's selected layout into quarantine. Operator-triggered only."""
    catalog: SovereignNineCatalog = load_catalog(catalog_path)
    entry = catalog.model_by_id(config.model_id)
    if entry is None:
        raise ValueError(f"unknown model_id {config.model_id!r}")
    if not entry.requires_hf_download:
        raise ValueError(f"model {config.model_id} does not use hf_download acquisition mode")

    client = hf_client or HfApiClient()
    upstream = preflight_upstream_model(entry, client)
    if not upstream.verified or upstream.layout is None:
        raise ValueError(f"upstream preflight failed for {config.model_id}: {upstream.reasons}")

    if connector is None:
        from src.storage.object_storage import ObjectStorageConnector

        connector = ObjectStorageConnector.from_env()

    revision = upstream.source_revision
    layout_paths = list(upstream.layout.all_paths)

    if config.journal_path.is_file():
        journal = TransferJournal.load(config.journal_path)
        if journal.source_revision != revision:
            raise ValueError(
                f"journal revision {journal.source_revision} != pinned upstream {revision}; "
                "start a new journal for a different revision"
            )
    else:
        journal = TransferJournal.create(
            model_id=entry.model_id,
            upstream_repo=entry.upstream_repo,
            source_revision=revision,
            destination_prefix=entry.quarantine_prefix,
            file_paths=layout_paths,
        )

    part_bytes = config.part_size_mb * 1024 * 1024
    chunk_bytes = config.chunk_size_mb * 1024 * 1024
    results: List[Dict[str, Any]] = []

    for record in journal.files:
        if record.state == TransferFileState.VERIFIED:
            results.append({"path": record.relative_path, "skipped": "verified"})
            continue

        last_error = ""
        for attempt in range(config.max_retries):
            try:
                if config.dry_run:
                    results.append({"path": record.relative_path, "dry_run": True})
                    break

                chunks, expected_size = stream_hf_file(
                    repo_id=entry.upstream_repo,
                    filename=record.relative_path,
                    revision=revision,
                    chunk_size=chunk_bytes,
                )
                record.state = TransferFileState.TRANSFERRING
                journal.save(config.journal_path)

                upload = multipart_upload_stream(
                    connector,
                    remote_key=record.destination_key,
                    chunks=chunks,
                    expected_size=expected_size,
                    part_size_bytes=part_bytes,
                    upload_id=record.multipart_upload_id,
                    completed_parts=record.completed_parts,
                    skip_if_verified_sha256=record.sha256,
                )
                record.sha256 = upload.sha256
                record.size_bytes = upload.size_bytes
                record.state = TransferFileState.UPLOADED
                record.verified_at = datetime.now(timezone.utc).isoformat()

                if config.verify_readback:
                    from src.acquisition.sovereign_nine.transfer.streaming_r2 import verify_remote_sha256_stream

                    ok = verify_remote_sha256_stream(
                        connector,
                        remote_key=record.destination_key,
                        expected_sha256=record.sha256,
                    )
                    if not ok:
                        raise RuntimeError("readback_sha256_mismatch")
                    record.state = TransferFileState.VERIFIED

                journal.save(config.journal_path)
                results.append(upload.to_dict())
                break
            except Exception as exc:
                last_error = type(exc).__name__
                record.last_error = last_error
                record.state = TransferFileState.FAILED
                journal.save(config.journal_path)
                time.sleep(_retry_backoff(attempt))
        else:
            results.append({"path": record.relative_path, "failed": last_error})

    return {
        "model_id": entry.model_id,
        "source_revision": revision,
        "destination_prefix": entry.quarantine_prefix,
        "progress": journal.progress_summary(),
        "files": results,
    }