"""Orchestrate resumable HF→R2 transfers for one catalog model."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, load_catalog
from src.acquisition.sovereign_nine.hf_preflight import HfApiClient, preflight_upstream_model
from src.acquisition.sovereign_nine.transfer.checksum_manifest import (
    ChecksumManifest,
    load_manifest_from_connector,
    persist_manifest,
)
from src.acquisition.sovereign_nine.transfer.hf_stream import digest_hf_byte_range, stream_hf_file
from src.acquisition.sovereign_nine.transfer.journal import TransferFileState, TransferJournal
from src.acquisition.sovereign_nine.transfer.streaming_r2 import multipart_upload_stream
from src.acquisition.sovereign_nine.transfer.upstream_digest import trusted_digest_by_path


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
    digest_map = trusted_digest_by_path(
        client,
        repo_id=entry.upstream_repo,
        paths=layout_paths,
        revision=revision,
    )
    size_by_path = {path: size for path, (size, _trusted) in digest_map.items()}
    trusted_by_path = {path: trusted for path, (_size, trusted) in digest_map.items()}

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
            size_by_path=size_by_path,
            trusted_sha_by_path=trusted_by_path,
        )
        journal.save(config.journal_path)

    manifest_local = config.journal_path.with_name(f"checksums-{entry.model_id}.json")
    checksum_manifest = (
        ChecksumManifest.load(manifest_local)
        if manifest_local.is_file()
        else load_manifest_from_connector(connector, model_id=entry.model_id)
    )
    if checksum_manifest is None:
        checksum_manifest = ChecksumManifest.create(model_id=entry.model_id, source_revision=revision)
        checksum_manifest.save(manifest_local)
    elif checksum_manifest.source_revision != revision:
        checksum_manifest = ChecksumManifest.create(model_id=entry.model_id, source_revision=revision)

    part_bytes = config.part_size_mb * 1024 * 1024
    chunk_bytes = config.chunk_size_mb * 1024 * 1024
    results: List[Dict[str, Any]] = []

    for record in journal.files:
        if record.state == TransferFileState.VERIFIED:
            results.append({"path": record.relative_path, "skipped": "verified"})
            continue

        if not record.trusted_sha256:
            _size, trusted = digest_map.get(record.relative_path, (0, ""))
            if trusted:
                record.trusted_sha256 = trusted
        if not record.size_bytes:
            record.size_bytes = int(size_by_path.get(record.relative_path, 0))

        last_error = ""
        for attempt in range(config.max_retries):
            try:
                if config.dry_run:
                    results.append({"path": record.relative_path, "dry_run": True})
                    break

                resume_bytes = TransferJournal.bytes_from_completed_parts(record.completed_parts)
                if resume_bytes != record.bytes_uploaded and record.completed_parts:
                    record.bytes_uploaded = resume_bytes

                digest_prefix: Optional[hashlib._Hash] = None
                if resume_bytes > 0:
                    digest_prefix = digest_hf_byte_range(
                        repo_id=entry.upstream_repo,
                        filename=record.relative_path,
                        revision=revision,
                        byte_length=resume_bytes,
                        chunk_size=chunk_bytes,
                    )

                chunks, expected_size = stream_hf_file(
                    repo_id=entry.upstream_repo,
                    filename=record.relative_path,
                    revision=revision,
                    chunk_size=chunk_bytes,
                    byte_offset=resume_bytes,
                )
                if expected_size <= 0 and record.size_bytes > 0:
                    expected_size = record.size_bytes

                record.state = TransferFileState.TRANSFERRING
                journal.save(config.journal_path)

                def _checkpoint(payload: Dict[str, Any]) -> None:
                    record.multipart_upload_id = str(payload.get("multipart_upload_id") or "")
                    record.completed_parts = list(payload.get("completed_parts") or [])
                    record.bytes_uploaded = int(payload.get("bytes_uploaded") or 0)
                    journal.save(config.journal_path)

                durable_sha = ""
                if record.state == TransferFileState.VERIFIED and record.sha256:
                    durable_sha = record.sha256
                manifest_sha = checksum_manifest.verified_sha256_for_key(record.destination_key)
                upload = multipart_upload_stream(
                    connector,
                    remote_key=record.destination_key,
                    chunks=chunks,
                    expected_size=expected_size,
                    part_size_bytes=part_bytes,
                    upload_id=record.multipart_upload_id,
                    completed_parts=record.completed_parts,
                    skip_if_verified_sha256=record.sha256 if record.sha256 else durable_sha,
                    manifest_verified_sha256=manifest_sha,
                    trusted_sha256=record.trusted_sha256,
                    on_checkpoint=_checkpoint,
                    verify_readback=config.verify_readback,
                    digest_prefix=digest_prefix,
                )

                if record.trusted_sha256 and not upload.trusted_sha256_matched:
                    raise RuntimeError("trusted_upstream_sha256_mismatch")

                record.sha256 = upload.sha256
                record.size_bytes = upload.size_bytes
                record.multipart_upload_id = ""
                record.completed_parts = []
                record.bytes_uploaded = upload.size_bytes
                record.state = TransferFileState.UPLOADED
                record.last_error = ""

                if config.verify_readback and not upload.readback_verified:
                    raise RuntimeError("readback_sha256_mismatch")

                if not upload.verified:
                    raise RuntimeError("integrity_verification_incomplete")

                verified_at = datetime.now(timezone.utc).isoformat()
                record.state = TransferFileState.VERIFIED
                record.verified_at = verified_at
                checksum_manifest.record_integrity_verified(
                    destination_key=record.destination_key,
                    sha256=record.sha256,
                    size_bytes=record.size_bytes,
                    trusted_sha256=record.trusted_sha256,
                    verified_at=verified_at,
                )
                journal.save(config.journal_path)
                persist_manifest(checksum_manifest, local_path=manifest_local, connector=connector)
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