"""Streaming multipart upload to Cloudflare R2 with SHA-256 metadata."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional

from src.storage.object_storage import ObjectStorageConnector, ObjectStorageChecksumError

logger = logging.getLogger("s3m.acquisition.streaming_r2")

_MIN_PART_BYTES = 5 * 1024 * 1024  # S3 multipart minimum (except final part)


@dataclass
class StreamingUploadResult:
    remote_key: str
    size_bytes: int
    sha256: str
    parts: int
    verified: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "remote_key": self.remote_key,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "parts": self.parts,
            "verified": self.verified,
        }


def validate_part_size(part_size_bytes: int) -> None:
    if part_size_bytes < _MIN_PART_BYTES:
        raise ValueError(f"part_size_bytes must be >= {_MIN_PART_BYTES}")


def multipart_upload_stream(
    connector: ObjectStorageConnector,
    *,
    remote_key: str,
    chunks: Iterator[bytes],
    expected_size: int,
    part_size_bytes: int,
    upload_id: str = "",
    completed_parts: Optional[List[Dict[str, Any]]] = None,
    skip_if_verified_sha256: str = "",
) -> StreamingUploadResult:
    """Upload from an iterator; compute SHA-256 in one pass."""
    validate_part_size(part_size_bytes)
    key = connector._normalize_key(remote_key)  # noqa: SLF001 — acquisition shares vault connector

    if skip_if_verified_sha256 and connector.file_exists(key):
        existing = connector.get_file_sha256(key)
        if existing and existing.lower() == skip_if_verified_sha256.lower():
            size = connector.get_file_size(key)
            return StreamingUploadResult(
                remote_key=key,
                size_bytes=size,
                sha256=existing.lower(),
                parts=0,
                verified=True,
            )
        if existing and existing.lower() != skip_if_verified_sha256.lower():
            raise ObjectStorageChecksumError(
                f"refusing to overwrite verified object {key} with different digest"
            )

    digest = hashlib.sha256()
    total = 0
    buffer = bytearray()
    parts_meta: List[Dict[str, Any]] = list(completed_parts or [])

    if connector._emulation_root is not None:  # noqa: SLF001
        path = connector._emulated_path(key)  # noqa: SLF001
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as fh:
            for block in chunks:
                digest.update(block)
                total += len(block)
                fh.write(block)
        return StreamingUploadResult(
            remote_key=key,
            size_bytes=total,
            sha256=digest.hexdigest(),
            parts=1,
            verified=True,
        )

    client = connector._client  # noqa: SLF001
    bucket = connector.bucket_name

    if upload_id:
        mpu_id = upload_id
    else:
        mpu = client.create_multipart_upload(
            Bucket=bucket,
            Key=key,
            Metadata={"sha256": "pending"},
        )
        mpu_id = str(mpu["UploadId"])

    part_number = len(parts_meta) + 1
    try:
        for block in chunks:
            digest.update(block)
            total += len(block)
            buffer.extend(block)
            while len(buffer) >= part_size_bytes:
                payload = bytes(buffer[:part_size_bytes])
                del buffer[:part_size_bytes]
                resp = client.upload_part(
                    Bucket=bucket,
                    Key=key,
                    UploadId=mpu_id,
                    PartNumber=part_number,
                    Body=payload,
                )
                parts_meta.append({"PartNumber": part_number, "ETag": resp["ETag"]})
                part_number += 1

        if buffer:
            if parts_meta and len(buffer) < _MIN_PART_BYTES:
                # Merge small tail into previous part by re-uploading last part is unsafe;
                # for HF files final part may be <5MB — allowed as last part.
                pass
            resp = client.upload_part(
                Bucket=bucket,
                Key=key,
                UploadId=mpu_id,
                PartNumber=part_number,
                Body=bytes(buffer),
            )
            parts_meta.append({"PartNumber": part_number, "ETag": resp["ETag"]})

        checksum = digest.hexdigest()
        client.complete_multipart_upload(
            Bucket=bucket,
            Key=key,
            UploadId=mpu_id,
            MultipartUpload={"Parts": parts_meta},
        )
        try:
            client.copy_object(
                Bucket=bucket,
                Key=key,
                CopySource={"Bucket": bucket, "Key": key},
                Metadata={"sha256": checksum},
                MetadataDirective="REPLACE",
            )
        except Exception:
            logger.warning("Could not attach sha256 metadata to %s; journal retains digest", key)
    except Exception:
        client.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=mpu_id)
        raise

    if expected_size and total != expected_size:
        raise ObjectStorageChecksumError(f"size mismatch for {key}: expected {expected_size} got {total}")

    remote_sha = connector.get_file_sha256(key)
    verified = bool(remote_sha and remote_sha.lower() == checksum)
    return StreamingUploadResult(
        remote_key=key,
        size_bytes=total,
        sha256=checksum,
        parts=len(parts_meta),
        verified=verified,
    )


def verify_remote_sha256_stream(
    connector: ObjectStorageConnector,
    *,
    remote_key: str,
    expected_sha256: str,
    chunk_size: int = 8 * 1024 * 1024,
) -> bool:
    """Read back object in bounded chunks to confirm SHA-256 (not ETag)."""
    key = connector._normalize_key(remote_key)  # noqa: SLF001
    if connector._emulation_root is not None:  # noqa: SLF001
        path = connector._emulated_path(key)  # noqa: SLF001
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            while True:
                block = fh.read(chunk_size)
                if not block:
                    break
                digest.update(block)
        return digest.hexdigest().lower() == expected_sha256.lower()

    client = connector._client  # noqa: SLF001
    digest = hashlib.sha256()
    resp = client.get_object(Bucket=connector.bucket_name, Key=key)
    body = resp["Body"]
    if hasattr(body, "iter_chunks"):
        for block in body.iter_chunks(chunk_size=chunk_size):
            if block:
                digest.update(block)
    else:
        while True:
            block = body.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest().lower() == expected_sha256.lower()