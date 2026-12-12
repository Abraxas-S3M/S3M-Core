"""pip-audit exception allowlist with mandatory expiry (MX-39)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import yaml


@dataclass(frozen=True)
class VulnException:
    id: str
    reason: str
    owner: str
    expires: date


@dataclass(frozen=True)
class VulnAllowlistIssue:
    kind: str
    message: str
    entry_id: str | None = None


@dataclass
class VulnAllowlist:
    exceptions: list[VulnException]

    def active_ids(self, *, today: date | None = None) -> set[str]:
        ref = today or datetime.now(timezone.utc).date()
        return {e.id for e in self.exceptions if e.expires >= ref}

    def is_allowed(self, vuln_id: str, *, today: date | None = None) -> bool:
        return vuln_id in self.active_ids(today=today)


def _parse_expiry(raw: Any) -> date:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("expires must be YYYY-MM-DD")
    return date.fromisoformat(raw.strip())


def load_vuln_allowlist(path: Path | str | None = None) -> VulnAllowlist:
    root = Path(__file__).resolve().parents[3]
    source = Path(path) if path else root / "configs" / "medical" / "vuln_allowlist.yaml"
    doc = yaml.safe_load(source.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"{source}: root must be a mapping")
    rows = doc.get("exceptions")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        raise ValueError("exceptions must be a list")
    parsed: list[VulnException] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"exceptions[{idx}] must be a mapping")
        for key in ("id", "reason", "owner", "expires"):
            if key not in row:
                raise ValueError(f"exceptions[{idx}] missing {key}")
        parsed.append(
            VulnException(
                id=str(row["id"]).strip(),
                reason=str(row["reason"]).strip(),
                owner=str(row["owner"]).strip(),
                expires=_parse_expiry(row["expires"]),
            )
        )
    return VulnAllowlist(exceptions=parsed)


def validate_allowlist_entries(
    allowlist: VulnAllowlist,
    *,
    today: date | None = None,
) -> list[VulnAllowlistIssue]:
    """Expired rows fail CI even when no vulnerability matches them."""
    ref = today or datetime.now(timezone.utc).date()
    issues: list[VulnAllowlistIssue] = []
    seen: set[str] = set()
    for entry in allowlist.exceptions:
        if not entry.id:
            issues.append(VulnAllowlistIssue(kind="invalid", message="empty vulnerability id", entry_id=None))
            continue
        if entry.id in seen:
            issues.append(
                VulnAllowlistIssue(kind="duplicate", message=f"duplicate allowlist id {entry.id}", entry_id=entry.id)
            )
        seen.add(entry.id)
        if entry.expires < ref:
            issues.append(
                VulnAllowlistIssue(
                    kind="expired",
                    message=f"allowlist entry expired on {entry.expires.isoformat()}",
                    entry_id=entry.id,
                )
            )
    return issues


def filter_audit_vulnerabilities(
    vuln_ids: Sequence[str],
    allowlist: VulnAllowlist,
    *,
    today: date | None = None,
) -> tuple[list[str], list[VulnAllowlistIssue]]:
    """Return vuln ids that remain after applying active allowlist entries."""
    validation = validate_allowlist_entries(allowlist, today=today)
    if validation:
        return list(vuln_ids), validation
    active = allowlist.active_ids(today=today)
    blocked = [vid for vid in vuln_ids if vid not in active]
    return blocked, []
