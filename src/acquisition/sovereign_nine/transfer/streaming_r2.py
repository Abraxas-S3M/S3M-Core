"""Streaming multipart upload to Cloudflare R2 with durable resume and integrity."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional

from botocore.exceptions import ClientError

from src.acquisition.sovereign_nine.transfer.safety import validate_acquisition_destination
from src.storage.object_storage import ObjectStorageChecksumError, ObjectStorageConnector

logger = logging.getLogger("s3m.acquisition.streaming_r2")

_MIN_PART_BYTES = 5 * 1024 * 1024  # S3 multipart minimum (except final part)

MultipartCheckpoint = Dict[str, Any]
OnMultipartCheckpoint = Callable[[MultipartCheckpoint], None]


@dataclass
class StreamingUploadResult:
    remote_key: str
    size_bytes: int
    sha256: str
    parts: int
    trusted_sha256_matched: bool
    readback_verified: bool
    trusted_sha256: str = ""

    @property
    def verified(self) -> bool:
        """True only when required integrity checks completed successfully."""
        if self.trusted_sha256:
            return self.trusted_sha256_matched and self.readback_verified
        return self.readback_verified

    def to_dict(self) -> Dict[str, Any]:
        return {
            "remote_key": self.remote_key,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "parts": self.parts,
            "trusted_sha256": self.trusted_sha256,
            "trusted_sha256_matched": self.trusted_sha256_matched,
            "readback_verified": self.readback_verified,
            "verified": self.verified,
        }


def validate_part_size(part_size_bytes: int) -> None:
    if part_size_bytes < _MIN_PART_BYTES:
        raise ValueError(f"part_size_bytes must be >= {_MIN_PART_BYTES}")


def _etag_matches(stored: str, remote: str) -> bool:
    return (stored or "").strip() == (remote or "").strip()


def list_and_validate_remote_parts(
    client: Any,
    *,
    bucket: str,
    key: str,
    upload_id: str,
    journal_parts: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Confirm in-flight multipart state on R2 matches the durable journal."""
    if not upload_id:
        raise ObjectStorageChecksumError("missing multipart upload_id on resume")
    try:
        remote_parts: List[Dict[str, Any]] = []
        marker = 0
        while True:
            kwargs: Dict[str, Any] = {
                "Bucket": bucket,
                "Key": key,
                "UploadId": upload_id,
            }
            if marker:
                kwargs["PartNumberMarker"] = marker
            resp = client.list_parts(**kwargs)
            for row in resp.get("Parts") or []:
                remote_parts.append(
                    {
                        "PartNumber": int(row["PartNumber"]),
                        "ETag": row["ETag"],
                        "Size": int(row.get("Size") or 0),
                    }
                )
            if not resp.get("IsTruncated"):
                break
            marker = int(resp.get("NextPartNumberMarker") or 0)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in {"NoSuchUpload", "InvalidUploadId", "404"}:
            raise ObjectStorageChecksumError(f"multipart upload_id invalid or expired: {upload_id}") from exc
        raise

    if not journal_parts:
        return sorted(remote_parts, key=lambda p: int(p["PartNumber"]))

    by_number = {int(p["PartNumber"]): p for p in remote_parts}
    validated: List[Dict[str, Any]] = []
    for part in sorted(journal_parts, key=lambda p: int(p["PartNumber"])):
        num = int(part["PartNumber"])
        remote = by_number.get(num)
        if remote is None:
            raise ObjectStorageChecksumError(f"journal part {num} missing on remote multipart upload")
        if not _etag_matches(str(part.get("ETag", "")), str(remote.get("ETag", ""))):
            raise ObjectStorageChecksumError(f"etag mismatch for part {num} on resume")
        validated.append(remote)
    return validated


def _checkpoint(
    callback: Optional[OnMultipartCheckpoint],
    *,
    upload_id: str,
    completed_parts: List[Dict[str, Any]],
    bytes_uploaded: int,
) -> None:
    if callback is None:
        return
    callback(
        {
            "multipart_upload_id": upload_id,
            "completed_parts": [dict(p) for p in completed_parts],
            "bytes_uploaded": bytes_uploaded,
        }
    )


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
    manifest_verified_sha256: str = "",
    trusted_sha256: str = "",
    on_checkpoint: Optional[OnMultipartCheckpoint] = None,
    verify_readback: bool = True,
    digest_prefix: Optional[Any] = None,
) -> StreamingUploadResult:
    """Upload from an iterator with resumable multipart and integrity gates."""
    validate_part_size(part_size_bytes)
    key = validate_acquisition_destination(
        bucket_name=connector.bucket_name,
        remote_key=connector._normalize_key(remote_key),  # noqa: SLF001
    )

    trusted = (trusted_sha256 or "").strip().lower()
    durable_digest = (
        (manifest_verified_sha256 or skip_if_verified_sha256 or "").strip().lower()
    )
    in_flight_multipart = bool(upload_id) or bool(completed_parts)
    if connector.file_exists(key) and not in_flight_multipart:
        size = connector.get_file_size(key)
        object_tags_digest = (connector.get_file_sha256(key) or "").strip().lower()
        if object_tags_digest and durable_digest and object_tags_digest != durable_digest:
            raise ObjectStorageChecksumError(
                f"refusing to overwrite object {key}: stored metadata digest disagrees with durable record"
            )
        if durable_digest:
            if not verify_readback:
                raise ObjectStorageChecksumError(
                    f"refusing skip for {key} without readback verification (R2 has no tagging API)"
                )
            readback_ok = verify_remote_sha256_stream(
                connector,
                remote_key=key,
                expected_sha256=durable_digest,
            )
            trusted_ok = (not trusted) or trusted == durable_digest
            if trusted and durable_digest != trusted:
                trusted_ok = False
            if readback_ok and (not trusted or trusted_ok):
                return StreamingUploadResult(
                    remote_key=key,
                    size_bytes=size,
                    sha256=durable_digest,
                    parts=0,
                    trusted_sha256=trusted,
                    trusted_sha256_matched=trusted_ok,
                    readback_verified=readback_ok,
                )
            raise ObjectStorageChecksumError(
                f"refusing to overwrite verified object {key}; readback or trusted digest failed"
            )
        raise ObjectStorageChecksumError(
            f"refusing to overwrite existing object {key} without durable checksum manifest or journal record"
        )

    parts_meta: List[Dict[str, Any]] = list(completed_parts or [])
    resume_bytes = sum(int(p.get("Size") or p.get("size_bytes") or 0) for p in parts_meta)

    if connector._emulation_root is not None:  # noqa: SLF001
        path = connector._emulated_path(key)  # noqa: SLF001
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = digest_prefix.copy() if digest_prefix is not None else hashlib.sha256()
        total = 0
        mode = "r+b" if resume_bytes and path.exists() else "wb"
        with path.open(mode) as fh:
            if resume_bytes:
                fh.seek(resume_bytes)
            for block in chunks:
                digest.update(block)
                total += len(block)
                fh.write(block)
        if expected_size and resume_bytes + total != expected_size:
            raise ObjectStorageChecksumError(
                f"size mismatch for {key}: expected {expected_size} got {resume_bytes + total}"
            )
        checksum = digest.hexdigest()
        trusted_ok = (not trusted) or checksum.lower() == trusted
        readback_ok = verify_remote_sha256_stream(connector, remote_key=key, expected_sha256=checksum) if verify_readback else True
        return StreamingUploadResult(
            remote_key=key,
            size_bytes=resume_bytes + total,
            sha256=checksum,
            parts=1,
            trusted_sha256=trusted,
            trusted_sha256_matched=trusted_ok,
            readback_verified=readback_ok,
        )

    client = connector._client  # noqa: SLF001
    bucket = connector.bucket_name

    if upload_id:
        parts_meta = list_and_validate_remote_parts(
            client,
            bucket=bucket,
            key=key,
            upload_id=upload_id,
            journal_parts=parts_meta,
        )
        resume_bytes = sum(int(p.get("Size") or 0) for p in parts_meta)
        mpu_id = upload_id
    else:
        mpu = client.create_multipart_upload(
            Bucket=bucket,
            Key=key,
            Metadata={"acquisition": "sovereign-nine-quarantine"},
        )
        mpu_id = str(mpu["UploadId"])
        _checkpoint(on_checkpoint, upload_id=mpu_id, completed_parts=[], bytes_uploaded=0)

    digest = digest_prefix.copy() if digest_prefix is not None else hashlib.sha256()
    total_new = 0
    buffer = bytearray()
    part_number = len(parts_meta) + 1

    try:
        for block in chunks:
            digest.update(block)
            total_new += len(block)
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
                parts_meta.append(
                    {"PartNumber": part_number, "ETag": resp["ETag"], "Size": len(payload)}
                )
                uploaded = sum(int(p.get("Size") or 0) for p in parts_meta)
                _checkpoint(on_checkpoint, upload_id=mpu_id, completed_parts=parts_meta, bytes_uploaded=uploaded)
                part_number += 1

        total_size = resume_bytes + total_new
        if expected_size and total_size != expected_size:
            raise ObjectStorageChecksumError(
                f"size mismatch for {key}: expected {expected_size} got {total_size}"
            )

        if buffer:
            resp = client.upload_part(
                Bucket=bucket,
                Key=key,
                UploadId=mpu_id,
                PartNumber=part_number,
                Body=bytes(buffer),
            )
            parts_meta.append(
                {"PartNumber": part_number, "ETag": resp["ETag"], "Size": len(buffer)}
            )
            _checkpoint(
                on_checkpoint,
                upload_id=mpu_id,
                completed_parts=parts_meta,
                bytes_uploaded=total_size,
            )

        checksum = digest.hexdigest()
        trusted_ok = (not trusted) or checksum.lower() == trusted

        complete_parts = [{"PartNumber": int(p["PartNumber"]), "ETag": p["ETag"]} for p in parts_meta]
        client.complete_multipart_upload(
            Bucket=bucket,
            Key=key,
            UploadId=mpu_id,
            MultipartUpload={"Parts": complete_parts},
        )

        readback_ok = False
        if verify_readback:
            expect = checksum
            readback_ok = verify_remote_sha256_stream(
                connector,
                remote_key=key,
                expected_sha256=expect,
            )
            if trusted and checksum.lower() != trusted:
                readback_ok = False

        return StreamingUploadResult(
            remote_key=key,
            size_bytes=total_size,
            sha256=checksum,
            parts=len(parts_meta),
            trusted_sha256=trusted,
            trusted_sha256_matched=trusted_ok,
            readback_verified=readback_ok,
        )
    except Exception as exc:
        if isinstance(exc, ObjectStorageChecksumError):
            raise
        logger.warning("Multipart upload interrupted for %s; session %s left for resume", key, mpu_id)
        raise


def verify_remote_sha256_stream(
    connector: ObjectStorageConnector,
    *,
    remote_key: str,
    expected_sha256: str,
    chunk_size: int = 8 * 1024 * 1024,
) -> bool:
    """Read back object in bounded chunks to confirm SHA-256 (never S3 multipart ETag)."""
    key = connector._normalize_key(remote_key)  # noqa: SLF001
    validate_acquisition_destination(bucket_name=connector.bucket_name, remote_key=key)
    want = (expected_sha256 or "").strip().lower()
    if not want:
        return False

    if connector._emulation_root is not None:  # noqa: SLF001
        path = connector._emulated_path(key)  # noqa: SLF001
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            while True:
                block = fh.read(chunk_size)
                if not block:
                    break
                digest.update(block)
        return digest.hexdigest().lower() == want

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
    return digest.hexdigest().lower() == want