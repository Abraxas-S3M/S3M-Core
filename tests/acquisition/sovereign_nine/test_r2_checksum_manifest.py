"""Cloudflare R2 compatibility: manifests, tagging removal, overwrite guards."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from src.acquisition.sovereign_nine.transfer.checksum_manifest import (
    ChecksumManifest,
    manifest_object_key,
    persist_manifest,
)
from src.acquisition.sovereign_nine.transfer.hf_stream import stream_hf_file
from src.acquisition.sovereign_nine.transfer.streaming_r2 import multipart_upload_stream
from src.storage.object_storage import ObjectStorageChecksumError, ObjectStorageConnector


def _quarantine_key(name: str) -> str:
    return f"s3m-core-models/01-quarantine-original/gpt-oss-120b/{name}"


def test_checksum_manifest_atomic_roundtrip(tmp_path: Path) -> None:
    manifest = ChecksumManifest.create(model_id="gpt_oss_120b", source_revision="rev")
    manifest.record_integrity_verified(
        destination_key=_quarantine_key("w.bin"),
        sha256="a" * 64,
        size_bytes=10,
        trusted_sha256="a" * 64,
        verified_at="2026-01-01T00:00:00+00:00",
    )
    path = tmp_path / "checksums.json"
    manifest.save(path)
    loaded = ChecksumManifest.load(path)
    assert loaded.verified_sha256_for_key(_quarantine_key("w.bin")) == "a" * 64
    assert not path.with_suffix(".json.tmp").exists()


def test_manifest_remote_key_under_00_manifests() -> None:
    key = manifest_object_key("gpt_oss_120b")
    assert key.startswith("s3m-core-models/00-manifests/")
    assert key.endswith(".json")


def test_multipart_never_calls_put_object_tagging(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(
        access_key="k",
        secret_key="s",
        endpoint_url="https://example.r2.cloudflarestorage.com",
        bucket_name="s3m-vault",
    )
    client = MagicMock()
    connector._client = client  # noqa: SLF001
    payload = b"p" * (6 * 1024 * 1024)
    stored: Dict[str, bytes] = {}

    def fake_get_object(**kwargs: Any) -> Dict[str, Any]:
        body = MagicMock()
        data = stored.get(kwargs["Key"], b"")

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
    client.create_multipart_upload.return_value = {"UploadId": "u1"}
    client.upload_part.return_value = {"ETag": '"e1"'}

    def complete(**kwargs: Any) -> None:
        stored[kwargs["Key"]] = payload

    client.complete_multipart_upload.side_effect = complete

    multipart_upload_stream(
        connector,
        remote_key=_quarantine_key("tag-free.bin"),
        chunks=iter([payload]),
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
        verify_readback=True,
    )
    assert not client.put_object_tagging.called


def test_skip_without_r2_tags_uses_journal_digest(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    payload = b"q" * (6 * 1024 * 1024)
    key = _quarantine_key("no-tags.bin")
    digest = hashlib.sha256(payload).hexdigest()
    first = multipart_upload_stream(
        connector,
        remote_key=key,
        chunks=iter([payload]),
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
        verify_readback=True,
    )
    assert first.readback_verified
    repeat = multipart_upload_stream(
        connector,
        remote_key=key,
        chunks=iter([b"x"]),
        expected_size=1,
        part_size_bytes=5 * 1024 * 1024,
        skip_if_verified_sha256=digest,
        verify_readback=True,
    )
    assert repeat.sha256 == digest
    assert repeat.parts == 0
    assert repeat.readback_verified


def test_refuse_overwrite_existing_without_durable_record(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    payload = b"y" * (6 * 1024 * 1024)
    key = _quarantine_key("stray.bin")
    multipart_upload_stream(
        connector,
        remote_key=key,
        chunks=iter([payload]),
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
        verify_readback=False,
    )
    with pytest.raises(ObjectStorageChecksumError, match="without durable checksum"):
        multipart_upload_stream(
            connector,
            remote_key=key,
            chunks=iter([b"z"]),
            expected_size=1,
            part_size_bytes=5 * 1024 * 1024,
            verify_readback=False,
        )


def test_manifest_persisted_to_emulated_r2(tmp_path: Path) -> None:
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault", bucket_name="s3m-vault")
    manifest = ChecksumManifest.create(model_id="gpt_oss_120b", source_revision="rev")
    local = tmp_path / "checksums-gpt_oss_120b.json"
    persist_manifest(manifest, local_path=local, connector=connector)
    remote_key = manifest_object_key("gpt_oss_120b")
    assert connector.file_exists(remote_key)
    doc = json.loads(connector.get_bytes(remote_key).decode("utf-8"))
    assert doc["schema"].startswith("sovereign_nine_checksum_manifest")


def test_hf_range_requires_206(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    class FakeResp:
        status_code = 200
        headers = {"Content-Length": "100"}
        url = "https://cdn.huggingface.co/x/file.bin"

        def iter_content(self, chunk_size: int = 0) -> Any:
            yield b"data"

        def close(self) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

        def __enter__(self) -> "FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    class FakeSession:
        def __init__(self) -> None:
            self.headers: Dict[str, str] = {}

        def head(self, url: str, **kwargs: Any) -> FakeResp:
            return FakeResp()

        def get(self, url: str, **kwargs: Any) -> FakeResp:
            calls["n"] += 1
            return FakeResp()

    monkeypatch.setattr("src.acquisition.sovereign_nine.transfer.hf_stream.requests.Session", FakeSession)
    monkeypatch.setattr(
        "src.acquisition.sovereign_nine.transfer.hf_stream.resolve_hf_download_url",
        lambda **_: ("https://cdn.huggingface.co/x/file.bin", 100),
    )
    chunks, _ = stream_hf_file(
        repo_id="a/b",
        filename="f.bin",
        revision="main",
        byte_offset=10,
        byte_limit=5,
    )
    with pytest.raises(ValueError, match="range_response_must_be_206"):
        list(chunks)