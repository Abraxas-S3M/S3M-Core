"""Durable transfer journal for resumable sovereign nine acquisitions."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional


class TransferFileState(str, Enum):
    PENDING = "pending"
    TRANSFERRING = "transferring"
    UPLOADED = "uploaded"
    VERIFIED = "verified"
    FAILED = "failed"


@dataclass
class TransferFileRecord:
    relative_path: str
    source_revision: str
    size_bytes: int
    destination_key: str
    state: TransferFileState = TransferFileState.PENDING
    sha256: str = ""
    trusted_sha256: str = ""
    multipart_upload_id: str = ""
    completed_parts: List[Dict[str, Any]] = field(default_factory=list)
    bytes_uploaded: int = 0
    last_error: str = ""
    verified_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["state"] = self.state.value
        return data

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "TransferFileRecord":
        state = TransferFileState(str(payload.get("state") or TransferFileState.PENDING.value))
        return cls(
            relative_path=str(payload.get("relative_path") or ""),
            source_revision=str(payload.get("source_revision") or ""),
            size_bytes=int(payload.get("size_bytes") or 0),
            destination_key=str(payload.get("destination_key") or ""),
            state=state,
            sha256=str(payload.get("sha256") or ""),
            trusted_sha256=str(payload.get("trusted_sha256") or ""),
            multipart_upload_id=str(payload.get("multipart_upload_id") or ""),
            completed_parts=list(payload.get("completed_parts") or []),
            bytes_uploaded=int(payload.get("bytes_uploaded") or 0),
            last_error=str(payload.get("last_error") or ""),
            verified_at=str(payload.get("verified_at") or ""),
        )


@dataclass
class TransferJournal:
    model_id: str
    upstream_repo: str
    source_revision: str
    destination_prefix: str
    created_at: str
    updated_at: str
    files: List[TransferFileRecord] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "source_revision": self.source_revision,
            "destination_prefix": self.destination_prefix,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "files": [f.to_dict() for f in self.files],
        }

    def save(self, path: Path) -> None:
        """Atomically persist journal so multipart IDs survive operator host crashes."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path) -> "TransferJournal":
        doc = json.loads(path.read_text(encoding="utf-8"))
        files = [TransferFileRecord.from_dict(row) for row in doc.get("files") or [] if isinstance(row, dict)]
        return cls(
            model_id=str(doc.get("model_id") or ""),
            upstream_repo=str(doc.get("upstream_repo") or ""),
            source_revision=str(doc.get("source_revision") or ""),
            destination_prefix=str(doc.get("destination_prefix") or ""),
            created_at=str(doc.get("created_at") or ""),
            updated_at=str(doc.get("updated_at") or ""),
            files=files,
        )

    @classmethod
    def create(
        cls,
        *,
        model_id: str,
        upstream_repo: str,
        source_revision: str,
        destination_prefix: str,
        file_paths: List[str],
        size_by_path: Optional[Dict[str, int]] = None,
        trusted_sha_by_path: Optional[Dict[str, str]] = None,
    ) -> "TransferJournal":
        now = datetime.now(timezone.utc).isoformat()
        prefix = destination_prefix.rstrip("/")
        records: List[TransferFileRecord] = []
        sizes = size_by_path or {}
        trusted = trusted_sha_by_path or {}
        for rel in file_paths:
            records.append(
                TransferFileRecord(
                    relative_path=rel,
                    source_revision=source_revision,
                    size_bytes=int(sizes.get(rel, 0)),
                    destination_key=f"{prefix}/{rel}",
                    trusted_sha256=str(trusted.get(rel, "") or ""),
                )
            )
        return cls(
            model_id=model_id,
            upstream_repo=upstream_repo,
            source_revision=source_revision,
            destination_prefix=destination_prefix,
            created_at=now,
            updated_at=now,
            files=records,
        )

    def file_by_path(self, relative_path: str) -> Optional[TransferFileRecord]:
        for row in self.files:
            if row.relative_path == relative_path:
                return row
        return None

    @staticmethod
    def bytes_from_completed_parts(completed_parts: List[Dict[str, Any]]) -> int:
        total = 0
        for part in completed_parts:
            total += int(part.get("Size") or part.get("size_bytes") or 0)
        return total

    def progress_summary(self) -> Dict[str, int]:
        counts: Dict[str, int] = {s.value: 0 for s in TransferFileState}
        for row in self.files:
            counts[row.state.value] = counts.get(row.state.value, 0) + 1
        return counts