#!/usr/bin/env python3
"""Pre-commit hook: block SQLite DBs and data/medical runtime paths from commits."""

from __future__ import annotations

import sys
from pathlib import Path

_BLOCKED_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".db-shm", ".db-wal"}
_BLOCKED_PREFIX = "data/medical/"


def main(argv: list[str]) -> int:
  violations: list[str] = []
  for raw in argv:
    path = Path(raw)
    posix = path.as_posix()
    if posix.startswith(_BLOCKED_PREFIX):
      violations.append(posix)
      continue
    suffix = path.suffix.lower()
    name = path.name.lower()
    if suffix in _BLOCKED_SUFFIXES or any(name.endswith(s) for s in _BLOCKED_SUFFIXES):
      violations.append(posix)
  if violations:
    print("Refusing to commit runtime medical/SQLite artifacts:", file=sys.stderr)
    for item in sorted(violations):
      print(f"  - {item}", file=sys.stderr)
    return 1
  return 0


if __name__ == "__main__":
  raise SystemExit(main(sys.argv[1:]))
