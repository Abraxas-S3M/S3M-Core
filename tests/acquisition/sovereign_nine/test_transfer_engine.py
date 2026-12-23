"""Transfer journal and emulated streaming upload tests."""

from __future__ import annotations

import io
from pathlib import Path

from src.acquisition.sovereign_nine.transfer.journal import TransferFileState, TransferJournal
from src.acquisition.sovereign_nine.transfer.streaming_r2 import multipart_upload_stream, validate_part_size
from src.storage.object_storage import ObjectStorageConnector


def test_journal_roundtrip(tmp_path: Path) -> None:
    journal = TransferJournal.create(
        model_id="gpt_oss_120b",
        upstream_repo="openai/gpt-oss-120b",
        source_revision="rev1",
        destination_prefix="s3m-core-models/01-quarantine-original/gpt-oss-120b/",
        file_paths=["config.json", "model-00001-of-00015.safetensors"],
        size_by_path={"config.json": 100},
    )
    path = tmp_path / "journal.json"
    journal.save(path)
    loaded = TransferJournal.load(path)
    assert loaded.model_id == "gpt_oss_120b"
    assert len(loaded.files) == 2


def test_multipart_stream_emulated(tmp_path: Path) -> None:
    validate_part_size(5 * 1024 * 1024)
    connector = ObjectStorageConnector(emulation_root=tmp_path / "vault")
    payload = b"x" * (6 * 1024 * 1024)
    chunks = iter([payload[: 3 * 1024 * 1024], payload[3 * 1024 * 1024 :]])

    result = multipart_upload_stream(
        connector,
        remote_key="s3m-core-models/01-quarantine-original/_multipart_probe_tests/payload.bin",
        chunks=chunks,
        expected_size=len(payload),
        part_size_bytes=5 * 1024 * 1024,
    )
    assert result.sha256
    assert result.size_bytes == len(payload)
    assert connector.file_exists(result.remote_key)


def test_journal_progress_counts() -> None:
    journal = TransferJournal.create(
        model_id="x",
        upstream_repo="a/b",
        source_revision="r",
        destination_prefix="pfx/",
        file_paths=["f1"],
    )
    journal.files[0].state = TransferFileState.VERIFIED
    assert journal.progress_summary()[TransferFileState.VERIFIED.value] == 1