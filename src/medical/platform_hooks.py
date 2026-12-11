"""MEDX platform hooks — consent, audit, notifications, i18n (MX-03; MX-07; MX-08 reminders)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone as dt_timezone
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, TypeVar, Union

from fastapi import HTTPException

from src.medical.access_lifecycle.enforcement import decide
from src.medical.workflow.principal import MedxWorkflowPrincipal

_LOG = logging.getLogger("medx.platform_hooks")
_I18N_ROOT = Path("configs/medical/i18n")
_AUDIT_LOCK = threading.RLock()
_CONSENT_LOCK = threading.RLock()

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class ScheduledNotificationRef:
    """Handle returned when a reminder rule is registered (MX-08)."""

    rule_id: str
    patient_id: str


def _audit_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_PLATFORM_AUDIT_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/platform")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "audit_chain.db")


def _consent_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_CONSENT_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/platform")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "consent.db")


@contextmanager
def _connect(path: str):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _init_audit(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS platform_audit (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            domain TEXT NOT NULL,
            event TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL
        );
        """
    )


def _init_consent(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS consent_grant (
            tenant_id TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            category TEXT NOT NULL,
            purpose TEXT NOT NULL,
            granted_at TEXT NOT NULL,
            granted_by TEXT,
            PRIMARY KEY (tenant_id, subject_id, category, purpose)
        );
        """
    )


def append_audit(domain: str, event: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Hash-chained audit entry for every state change (tamper-evident operations log)."""
    recorded_at = datetime.now(dt_timezone.utc).isoformat()
    body = json.dumps(payload, sort_keys=True, default=str)
    with _AUDIT_LOCK:
        with _connect(_audit_db_path()) as conn:
            _init_audit(conn)
            row = conn.execute(
                "SELECT entry_hash FROM platform_audit ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = str(row["entry_hash"]) if row else "0" * 64
            entry_hash = hashlib.sha256(
                f"{prev_hash}|{domain}|{event}|{recorded_at}|{body}".encode()
            ).hexdigest()
            conn.execute(
                """
                INSERT INTO platform_audit (domain, event, payload_json, recorded_at, prev_hash, entry_hash)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (domain, event, body, recorded_at, prev_hash, entry_hash),
            )
            seq = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    return {"seq": seq, "entry_hash": entry_hash, "recorded_at": recorded_at}


def grant_consent(
    *,
    tenant_id: str,
    subject_id: str,
    category: str,
    purpose: str,
    granted_by: Optional[str] = None,
) -> None:
    """Test and operator helper — records an explicit consent grant (telehealth / legacy hook)."""
    granted_at = datetime.now(dt_timezone.utc).isoformat()
    with _CONSENT_LOCK:
        with _connect(_consent_db_path()) as conn:
            _init_consent(conn)
            conn.execute(
                """
                INSERT OR REPLACE INTO consent_grant
                    (tenant_id, subject_id, category, purpose, granted_at, granted_by)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tenant_id, subject_id, category, purpose, granted_at, granted_by),
            )


def has_consent(*, tenant_id: str, subject_id: str, category: str, purpose: str) -> bool:
    with _CONSENT_LOCK:
        with _connect(_consent_db_path()) as conn:
            _init_consent(conn)
            row = conn.execute(
                """
                SELECT 1 FROM consent_grant
                WHERE tenant_id = ? AND subject_id = ? AND category = ? AND purpose = ?
                """,
                (tenant_id, subject_id, category, purpose),
            ).fetchone()
    return row is not None


def _resolve_principal(args: tuple[Any, ...], kwargs: Dict[str, Any]) -> Optional[MedxWorkflowPrincipal]:
    principal = kwargs.get("principal")
    if isinstance(principal, MedxWorkflowPrincipal):
        return principal
    for value in args:
        if isinstance(value, MedxWorkflowPrincipal):
            return value
    return None


def _resolve_patient_ref(kwargs: Dict[str, Any]) -> str:
    for key in ("patient_ref", "patient_id", "subject_id"):
        raw = kwargs.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return ""


def _enforce_consent(category: str, purpose: str, kwargs: Dict[str, Any], args: tuple[Any, ...]) -> None:
    principal = _resolve_principal(args, kwargs)
    patient_ref = _resolve_patient_ref(kwargs)
    if principal is not None and patient_ref:
        decision = decide(principal, patient_ref, category, purpose)
        if not decision.allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "reason": decision.reason,
                    "category": decision.normalized_category,
                    "purpose": decision.normalized_purpose,
                },
            )
        return
    tenant_id = str(kwargs.get("tenant_id") or kwargs.get("consent_tenant_id") or "")
    subject_id = str(kwargs.get("subject_id") or kwargs.get("patient_id") or "")
    if tenant_id and subject_id:
        if not has_consent(tenant_id=tenant_id, subject_id=subject_id, category=category, purpose=purpose):
            raise HTTPException(status_code=403, detail=f"consent_required:{category}:{purpose}")
        return
    raise HTTPException(status_code=400, detail="consent_context_missing")


def require_consent(category: str, purpose: str) -> Callable[[F], F]:
    """Decorator: MX-07 patient grants via principal, or MX-03 tenant/subject consent table."""

    def decorator(fn: F) -> F:
        @wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            _enforce_consent(category, purpose, kwargs, args)
            return await fn(*args, **kwargs)

        @wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            _enforce_consent(category, purpose, kwargs, args)
            return fn(*args, **kwargs)

        import asyncio

        if asyncio.iscoroutinefunction(fn):
            return async_wrapper  # type: ignore[return-value]
        return sync_wrapper  # type: ignore[return-value]

    return decorator


_NOTIFICATIONS: List[Dict[str, Any]] = []
_NOTIFICATION_LOCK = threading.RLock()


def schedule_notification(
    *,
    tenant_id: str = "",
    recipient_id: str = "",
    recipient_ref: str = "",
    channel: str = "in_app",
    template_key: str,
    locale: str = "en",
    payload: Optional[Dict[str, Any]] = None,
    patient_id: str = "",
    reminder_kind: str = "",
    timezone: str = "UTC",
    rrule: Optional[str] = None,
    fire_at: Optional[str] = None,
    channels: Optional[Sequence[str]] = None,
    quiet_hours: Optional[tuple[str, str]] = None,
    language: str = "",
    linked_resource: Optional[Mapping[str, str]] = None,
    critical: bool = False,
    escalation_team_id: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    domain: str = "reminders",
) -> Union[str, ScheduledNotificationRef]:
    """Telehealth in-process queue, or MX-08 reminder engine when ``reminder_kind`` is set."""
    if reminder_kind:
        from src.medical.reminders.service import get_reminder_engine

        pid = patient_id or recipient_id or recipient_ref
        lang = language or locale or "en"
        chans = list(channels) if channels is not None else [channel]
        engine = get_reminder_engine()
        rule_id = engine.register_rule_from_schedule(
            patient_id=pid,
            reminder_kind=reminder_kind,
            template_key=template_key,
            timezone=timezone,
            rrule=rrule,
            fire_at=fire_at,
            channels=chans,
            quiet_hours=quiet_hours,
            language=lang,
            linked_resource=dict(linked_resource or {}),
            critical=critical,
            escalation_team_id=escalation_team_id,
            metadata=dict(metadata or {}),
        )
        append_audit(
            domain,
            "reminder_rule_scheduled",
            {
                "rule_id": rule_id,
                "patient_id": pid,
                "reminder_kind": reminder_kind,
                "channels": chans,
                "critical": critical,
            },
        )
        return ScheduledNotificationRef(rule_id=rule_id, patient_id=pid)

    recipient = recipient_id or recipient_ref
    tid = tenant_id or "synthetic-tenant-a"
    notif_id = hashlib.sha256(
        f"{tid}|{recipient}|{template_key}|{datetime.now(dt_timezone.utc).isoformat()}".encode()
    ).hexdigest()[:16]
    with _NOTIFICATION_LOCK:
        _NOTIFICATIONS.append(
            {
                "notification_id": notif_id,
                "tenant_id": tid,
                "recipient_id": recipient,
                "channel": channel,
                "template_key": template_key,
                "locale": locale,
                "payload": payload or {},
            }
        )
    append_audit(
        "notification",
        "scheduled",
        {"notification_id": notif_id, "tenant_id": tid, "recipient": recipient, "template_key": template_key},
    )
    return notif_id


def pending_notifications() -> List[Dict[str, Any]]:
    with _NOTIFICATION_LOCK:
        return list(_NOTIFICATIONS)


def clear_pending_notifications() -> None:
    with _NOTIFICATION_LOCK:
        _NOTIFICATIONS.clear()


def reset_audit_chain_for_tests() -> None:
    """Testing helper — clears in-process telehealth notification queue."""
    clear_pending_notifications()


_I18N_CACHE: Dict[str, Dict[str, str]] = {}


def _load_locale(domain: str, locale: str) -> Dict[str, str]:
    key = f"{domain}:{locale}"
    if key in _I18N_CACHE:
        return _I18N_CACHE[key]
    path = _I18N_ROOT / f"{domain}.{locale}.json"
    if not path.is_file():
        _I18N_CACHE[key] = {}
        return _I18N_CACHE[key]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        _LOG.warning("i18n_load_failed domain=%s locale=%s err=%s", domain, locale, exc)
        data = {}
    strings = data if isinstance(data, dict) else {}
    _I18N_CACHE[key] = {str(k): str(v) for k, v in strings.items()}
    return _I18N_CACHE[key]


def t(key: str, locale: str = "en", *, domain: str = "telehealth") -> str:
    """User-facing string lookup — keys live in configs/medical/i18n/<domain>.<locale>.json."""
    table = _load_locale(domain, locale)
    if key in table:
        return table[key]
    if locale != "en":
        return _load_locale(domain, "en").get(key, key)
    return key


def clear_i18n_cache() -> None:
    _I18N_CACHE.clear()
