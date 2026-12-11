"""Public-repo hygiene: no tracked SQLite stores or committed live secrets."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]

_BLOCKED_TRACKED_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")
_PLACEHOLDER_ENV = re.compile(
    r"^(?:changeme|replace[-_]?me|your[-_]?|<.*>|xxx+|TODO|PLACEHOLDER).*$",
    re.IGNORECASE,
)
_LOCAL_DEV_VALUE = re.compile(
    r"^(?:https?|wss?|ws)://(localhost|127\.0\.0\.1)(:\d+)?(/.*)?$",
    re.IGNORECASE,
)


def _git_ls_files() -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def test_git_tracks_no_sqlite_database_artifacts() -> None:
    tracked = _git_ls_files()
    violations = [
        path
        for path in tracked
        if path.lower().endswith(_BLOCKED_TRACKED_SUFFIXES)
        or any(part.endswith(_BLOCKED_TRACKED_SUFFIXES) for part in path.lower().split("/"))
    ]
    assert not violations, f"tracked database artifacts must be removed: {violations}"


def test_tracked_env_files_use_placeholders_only() -> None:
    tracked = set(_git_ls_files())
    if ".env" not in tracked:
        return
    path = _REPO / ".env"
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("VITE_"):
            continue
        _, _, value = stripped.partition("=")
        value = value.strip().strip('"').strip("'")
        if not value:
            continue
        allowed = _PLACEHOLDER_ENV.match(value) or _LOCAL_DEV_VALUE.match(value) or value in {
            "false",
            "true",
            "0",
            "1",
        }
        assert allowed, f".env value looks non-placeholder: {stripped[:40]}..."
