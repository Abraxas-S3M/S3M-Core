"""Post-transfer verification helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from src.acquisition.sovereign_nine.transfer.journal import TransferFileState, TransferJournal
from src.acquisition.sovereign_nine.transfer.streaming_r2 import verify_remote_sha256_stream


def verify_journal_files(
    journal_path: Path,
    *,
    connector: Any,
    streaming: bool = True,
) -> Dict[str, Any]:
    journal = TransferJournal.load(journal_path)
    rows: List[Dict[str, Any]] = []
    for record in journal.files:
        if not record.sha256:
            rows.append({"path": record.relative_path, "verified": False, "reason": "missing_journal_sha256"})
            continue
        ok = verify_remote_sha256_stream(
            connector,
            remote_key=record.destination_key,
            expected_sha256=record.sha256,
        )
        if ok:
            record.state = TransferFileState.VERIFIED
        rows.append({"path": record.relative_path, "verified": ok})
    journal.save(journal_path)
    return {
        "model_id": journal.model_id,
        "source_revision": journal.source_revision,
        "results": rows,
        "all_verified": all(r["verified"] for r in rows),
    }