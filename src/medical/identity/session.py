"""Server-side session cookie resolution and expiry enforcement."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from src.medical.identity.config import IdentityPolicy, load_identity_policy
from src.medical.identity.store import IdentityStore, MedxIdentitySession, get_identity_store


def _parse_iso(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def session_is_valid(session: MedxIdentitySession, now: Optional[datetime] = None) -> bool:
    current = now or datetime.now(timezone.utc)
    abs_exp = _parse_iso(session.absolute_expires_at)
    idle_exp = _parse_iso(session.idle_expires_at)
    if abs_exp is not None and current >= abs_exp:
        return False
    if idle_exp is not None and current >= idle_exp:
        return False
    return True


def resolve_session_principal(
    session_id: str,
    *,
    store: Optional[IdentityStore] = None,
    policy: Optional[IdentityPolicy] = None,
) -> Optional[Tuple[MedxIdentitySession, Dict[str, Any]]]:
    pol = policy or load_identity_policy()
    sid = (session_id or "").strip()
    if not sid:
        return None
    st = store or get_identity_store()
    record = st.get_session(sid)
    if record is None:
        return None
    if not session_is_valid(record):
        st.delete_session(sid)
        return None
    st.touch_session(sid, idle_minutes=pol.idle_timeout_minutes)
    try:
        claims = json.loads(record.claims_json or "{}")
    except json.JSONDecodeError:
        claims = {}
    if not isinstance(claims, dict):
        claims = {}
    return record, claims
