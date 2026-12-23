"""Reliability and security tests for sovereign nine streaming acquisition."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from src.acquisition.sovereign_nine.transfer.hf_stream import redact_url
from src.acquisition.sovereign_nine.transfer.journal import TransferJournal
from src.acquisition.sovereign_nine.transfer.safety import AcquisitionSafetyError, validate_acquisition_destination
from src.acquisition.sovereign_nine.transfer.streaming_r2 import (
    list_and_validate_remote_parts,
    multipart_upload_stream,
)
from src.storage.object_storage import ObjectStorageChecksumError, ObjectStorageConnector


def _quarantine_key(name: str) -> str:
    return f"s3m-core-models/01-quarantine-original/gpt-oss-120b/{name}"


def test_validate_acquisition_destination_blocks_wrong_bucket() -> None:
    with pytest.raises(AcquisitionSafetyError):
        validate_acquisition_destination(bucket_name="other-bucket", remote_key=_quarantine_key("w.bin"))


def test_validate_acquisition_destination_blocks_tigon() -> None:
    with pytest.raises(AcquisitionSafetyError):
        validate_acquisition_destination(
            bucket_name="s3m-vault",
            remote_key="s3m-core-models/01-quarantine-original/project-tigon/weights.bin",
        )


def test_journal_atomic_save(tmp_path: Path) -> None:
    journal = TransferJournal.create(
        model_id="x",
        upstream_repo="a/b",
        source_revision="rev",
        destination_prefix="s3m-core-models/01-quarantine-original/x/",
        file_paths=["f.bin"],
    )
    path = tmp_path / "journal.json"
    journal.save(path)
    assert path.exists()
    assert not path.with_suffix(".json.tmp").exists()


def test_redact_url_strips_signed_query() -> None:
    url = "https://cdn.huggingface.co/x/y?X-Amz-Signature=secret&token=abc"
    assert "?" not in redact_url(url)
    assert "secret" not in redact_url(url)


def test_multipart_stream_emulated_quarantine(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    payload = b"x" * (6 * 1024 * 1024)
    result = multipart_upload_stream(
        connector,
        remote_key=_quarantine_key("payload.bin"),
        chunks=iter([payload[: 3 * 1024 * 1024], payload[3 * 1024 * 1024 :]]),
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
        verify_readback=True,
    )
    assert result.sha256 == hashlib.sha256(payload).hexdigest()
    assert result.readback_verified


def test_mock_multipart_resume_after_interrupted_upload(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(
        access_key="k",
        secret_key="s",
        endpoint_url="https://example.r2.cloudflarestorage.com",
        bucket_name="s3m-vault",
    )
    client = MagicMock()
    connector._client = client  # noqa: SLF001
    payload = b"b" * (11 * 1024 * 1024)
    part_size = 5 * 1024 * 1024
    checkpoints: List[Dict[str, Any]] = []

    stored: Dict[str, bytes] = {}

    def fake_get_object(**kwargs: Any) -> Dict[str, Any]:
        key = kwargs["Key"]
        body = MagicMock()
        data = stored.get(key, b"")

        def _iter(_chunk: int) -> Any:
            yield data

        body.iter_chunks = lambda chunk_size=8 * 1024 * 1024: _iter(chunk_size)
        return {"Body": body}

    client.get_object.side_effect = fake_get_object

    def head_object(**kwargs: Any) -> Dict[str, Any]:
        if kwargs["Key"] not in stored:
            raise ClientError({"Error": {"Code": "404", "Message": "missing"}}, "HeadObject")
        return {"ContentLength": len(stored[kwargs["Key"]])}

    client.head_object.side_effect = head_object

    def capture_complete(**kwargs: Any) -> None:
        stored[kwargs["Key"]] = payload

    client.complete_multipart_upload.side_effect = capture_complete
    client.create_multipart_upload.return_value = {"UploadId": "mpu-1"}

    calls = {"n": 0}

    def upload_part(**kwargs: Any) -> Dict[str, str]:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("network_drop")
        return {"ETag": f'"etag-{kwargs["PartNumber"]}"'}

    client.upload_part.side_effect = upload_part

    with pytest.raises(RuntimeError, match="network_drop"):
        multipart_upload_stream(
            connector,
            remote_key=_quarantine_key("big.bin"),
            chunks=iter([payload]),
            expected_size=len(payload),
            part_size_bytes=part_size,
            on_checkpoint=lambda s: checkpoints.append(dict(s)),
            verify_readback=False,
        )
    assert checkpoints[-1]["multipart_upload_id"] == "mpu-1"
    assert len(checkpoints[-1]["completed_parts"]) == 1
    client.abort_multipart_upload.assert_not_called()

    client.upload_part.side_effect = [
        {"ETag": '"etag-2"'},
        {"ETag": '"etag-3"'},
    ]
    client.list_parts.return_value = {
        "Parts": [{"PartNumber": 1, "ETag": '"etag-1"', "Size": part_size}],
        "IsTruncated": False,
    }
    digest_prefix = hashlib.sha256(payload[:part_size])
    result = multipart_upload_stream(
        connector,
        remote_key=_quarantine_key("big.bin"),
        chunks=iter([payload[part_size:]]),
        expected_size=len(payload),
        part_size_bytes=part_size,
        upload_id="mpu-1",
        completed_parts=checkpoints[-1]["completed_parts"],
        digest_prefix=digest_prefix,
        verify_readback=True,
    )
    assert result.size_bytes == len(payload)
    assert result.sha256 == hashlib.sha256(payload).hexdigest()


def test_invalid_multipart_upload_id_rejected() -> None:
    client = MagicMock()
    client.list_parts.side_effect = ClientError(
        {"Error": {"Code": "NoSuchUpload", "Message": "gone"}},
        "ListParts",
    )
    with pytest.raises(ObjectStorageChecksumError, match="invalid or expired"):
        list_and_validate_remote_parts(
            client,
            bucket="s3m-vault",
            key=_quarantine_key("w.bin"),
            upload_id="expired-id",
            journal_parts=[],
        )


def test_size_validated_before_complete(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    payload = b"x" * (6 * 1024 * 1024)
    with pytest.raises(ObjectStorageChecksumError, match="size mismatch"):
        multipart_upload_stream(
            connector,
            remote_key=_quarantine_key("short.bin"),
            chunks=iter([payload]),
            expected_size=len(payload) + 1,
            part_size_bytes=5 * 1024 * 1024,
            verify_readback=False,
        )


def test_refuse_overwrite_verified_object(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    key = _quarantine_key("locked.bin")
    payload = b"z" * (6 * 1024 * 1024)
    multipart_upload_stream(
        connector,
        remote_key=key,
        chunks=iter([payload]),
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
        verify_readback=False,
    )
    with pytest.raises(ObjectStorageChecksumError, match="refusing to overwrite"):
        multipart_upload_stream(
            connector,
            remote_key=key,
            chunks=iter([b"other"]),
            expected_size=5,
            part_size_bytes=5 * 1024 * 1024,
            skip_if_verified_sha256="deadbeef",
            verify_readback=False,
        )


def test_trusted_checksum_mismatch_flagged(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    payload = b"t" * (6 * 1024 * 1024)
    result = multipart_upload_stream(
        connector,
        remote_key=_quarantine_key("trusted.bin"),
        chunks=iter([payload]),
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
        trusted_sha256="0" * 64,
        verify_readback=True,
    )
    assert not result.trusted_sha256_matched
    assert not result.verified