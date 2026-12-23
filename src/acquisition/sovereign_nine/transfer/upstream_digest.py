"""Trusted publisher digests from Hugging Face path metadata (LFS OID / sha256)."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Protocol, Sequence


class PathsInfoClient(Protocol):
    def get_paths_info(
        self,
        repo_id: str,
        paths: Sequence[str],
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> Sequence[Any]:
        ...


def _digest_from_row(row: Any) -> tuple[int, str]:
    size = int(getattr(row, "size", 0) or 0)
    lfs = getattr(row, "lfs", None)
    trusted = ""
    if lfs is not None:
        oid = str(getattr(lfs, "oid", "") or getattr(lfs, "sha256", "") or "").strip().lower()
        if oid.startswith("sha256:"):
            oid = oid.split(":", 1)[1]
        if len(oid) == 64 and all(c in "0123456789abcdef" for c in oid):
            trusted = oid
    path = str(getattr(row, "path", "") or getattr(row, "rfilename", "") or "")
    return size, trusted


def trusted_digest_by_path(
    client: PathsInfoClient,
    *,
    repo_id: str,
    paths: Sequence[str],
    revision: str,
) -> dict[str, tuple[int, str]]:
    """Map relative path -> (size_bytes, trusted_sha256 or '')."""
    out: dict[str, tuple[int, str]] = {}
    batch = list(paths)
    for start in range(0, len(batch), 40):
        chunk = batch[start : start + 40]
        for row in client.get_paths_info(repo_id, chunk, repo_type="model", revision=revision):
            size, trusted = _digest_from_row(row)
            path = str(getattr(row, "path", "") or getattr(row, "rfilename", "") or "")
            if path:
                out[path] = (size, trusted)
    return out


def trusted_digest_from_map(
    digest_map: Mapping[str, tuple[int, str]],
    relative_path: str,
) -> tuple[int, str]:
    if relative_path in digest_map:
        return digest_map[relative_path]
    basename = relative_path.split("/")[-1]
    for path, value in digest_map.items():
        if path == basename or path.endswith(f"/{basename}"):
            return value
    return 0, ""