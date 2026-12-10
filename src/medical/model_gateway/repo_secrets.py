"""Repository credential pattern scan — blocks committed API keys before gateway go-live."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Pattern, Sequence, Tuple

# High-confidence vendor key shapes (exclude short slug false positives like xai-ethicalml).
CREDENTIAL_PATTERNS: Sequence[Tuple[str, Pattern[str]]] = (
    ("xai_api_key", re.compile(r"\bxai-[A-Za-z0-9]{24,}\b")),
    ("openai_style_sk", re.compile(r"\bsk-(?:live|test|proj)-[A-Za-z0-9]{10,}\b")),
    ("openai_style_sk_long", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{34,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9-]{20,}\b")),
)

DEFAULT_SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".mypy_cache",
        ".pytest_cache",
        "dist",
        "build",
        ".eggs",
    }
)

DEFAULT_SKIP_SUFFIXES = frozenset(
    {
        ".pyc",
        ".pyo",
        ".so",
        ".dll",
        ".dylib",
        ".bin",
        ".safetensors",
        ".ckpt",
        ".pt",
        ".onnx",
        ".zip",
        ".tar",
        ".gz",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".pdf",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".woff",
        ".woff2",
    }
)

# Scanned extensions — text sources only; keys must not appear in committed config either.
DEFAULT_TEXT_SUFFIXES = frozenset(
    {
        "",
        ".py",
        ".pyi",
        ".md",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".ini",
        ".cfg",
        ".env",
        ".env.example",
        ".sh",
        ".bash",
        ".html",
        ".js",
        ".ts",
        ".tsx",
        ".css",
        ".txt",
        ".rst",
        ".xml",
    }
)


@dataclass(frozen=True)
class CredentialMatch:
    pattern_name: str
    path: str
    line_no: int
    excerpt: str

    def to_dict(self) -> dict:
        return {
            "pattern": self.pattern_name,
            "path": self.path,
            "line": self.line_no,
            "excerpt": self.excerpt,
        }


def _should_scan_file(path: Path) -> bool:
    if any(part in DEFAULT_SKIP_DIR_NAMES for part in path.parts):
        return False
    if path.suffix.lower() in DEFAULT_SKIP_SUFFIXES:
        return False
    if path.suffix.lower() not in DEFAULT_TEXT_SUFFIXES and path.name not in DEFAULT_TEXT_SUFFIXES:
        return False
    return True


def _line_allowed(line: str, *, rel_path: str = "") -> bool:
    """Allow documented placeholders and intentional test redaction tokens."""
    normalized = line.lower()
    if "example" in normalized and "key" in normalized:
        return True
    if "placeholder" in normalized or "redacted" in normalized:
        return True
    if "your_" in normalized and "here" in normalized:
        return True
    # Deterministic uppercase fixtures in unit tests (not entropic secrets).
    if re.search(r"sk-[A-Z]{20,}", line) and "/tests/" in rel_path.replace("\\", "/"):
        return True
    if "fake" in normalized or "dummy" in normalized:
        return True
    return False


def scan_repo_for_credential_patterns(
    repo_root: Path,
    *,
    patterns: Sequence[Tuple[str, Pattern[str]]] = CREDENTIAL_PATTERNS,
    max_file_bytes: int = 2_000_000,
) -> List[CredentialMatch]:
    """Walk repo text files and return credential pattern hits (empty list = pass)."""
    root = repo_root.resolve()
    hits: List[CredentialMatch] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or not _should_scan_file(path):
            continue
        try:
            if path.stat().st_size > max_file_bytes:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = str(path.relative_to(root))
        for line_no, line in enumerate(text.splitlines(), start=1):
            if _line_allowed(line, rel_path=rel):
                continue
            for name, pattern in patterns:
                if pattern.search(line):
                    excerpt = line.strip()
                    if len(excerpt) > 160:
                        excerpt = excerpt[:157] + "..."
                    hits.append(
                        CredentialMatch(
                            pattern_name=name,
                            path=rel,
                            line_no=line_no,
                            excerpt=excerpt,
                        )
                    )
                    break
    return hits


def format_credential_scan_report(matches: Iterable[CredentialMatch]) -> str:
    lines = ["Committed credential pattern scan failed:"]
    for match in matches:
        lines.append(f"  - {match.pattern_name}: {match.path}:{match.line_no} — {match.excerpt}")
    return "\n".join(lines)