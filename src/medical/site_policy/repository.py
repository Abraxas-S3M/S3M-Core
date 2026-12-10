"""SQLite persistence for site policy releases, drafts, and artifact pins."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional

from src.medical.site_policy.models import (
    ArtifactPolicyPin,
    CapabilityBinding,
    DraftStatus,
    PolicyChangeDraft,
    SiteReleaseReference,
)


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _json_loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


class SitePolicyReleaseRepository:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._lock = Lock()
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS site_release_active (
                    site_id TEXT PRIMARY KEY,
                    body TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS site_release_history (
                    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    site_id TEXT NOT NULL,
                    release_reference_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    activated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_release_history_site ON site_release_history(site_id);
                CREATE TABLE IF NOT EXISTS policy_drafts (
                    draft_id TEXT PRIMARY KEY,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_policy_drafts_status ON policy_drafts(status);
                CREATE TABLE IF NOT EXISTS artifact_pins (
                    artifact_kind TEXT NOT NULL,
                    artifact_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY (artifact_kind, artifact_id)
                );
                CREATE TABLE IF NOT EXISTS pending_activation (
                    site_id TEXT NOT NULL,
                    draft_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY (site_id, draft_id)
                );
                CREATE TABLE IF NOT EXISTS replay_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    body TEXT NOT NULL
                );
                """
            )
            self.conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def get_active_release(self, site_id: str) -> Optional[SiteReleaseReference]:
        row = self.conn.execute(
            "SELECT body FROM site_release_active WHERE site_id=?",
            (site_id,),
        ).fetchone()
        if not row:
            return None
        return self._release_from_dict(_json_loads(row["body"]))

    def list_active_releases(self) -> List[SiteReleaseReference]:
        rows = self.conn.execute("SELECT body FROM site_release_active").fetchall()
        return [self._release_from_dict(_json_loads(r["body"])) for r in rows]

    def save_active_release(self, release: SiteReleaseReference, *, activated_at: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO site_release_active (site_id, body, updated_at)
                VALUES (?,?,?)
                """,
                (release.site_id, _json_dumps(release.to_dict()), activated_at),
            )
            conn.execute(
                """
                INSERT INTO site_release_history (site_id, release_reference_id, body, activated_at)
                VALUES (?,?,?,?)
                """,
                (
                    release.site_id,
                    release.release_reference_id,
                    _json_dumps(release.to_dict()),
                    activated_at,
                ),
            )

    def prior_release_reference_id(self, site_id: str, skip_current: str) -> Optional[str]:
        row = self.conn.execute(
            """
            SELECT release_reference_id FROM site_release_history
            WHERE site_id=? AND release_reference_id!=?
            ORDER BY history_id DESC LIMIT 1
            """,
            (site_id, skip_current),
        ).fetchone()
        return str(row["release_reference_id"]) if row else None

    def get_history(self, site_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT release_reference_id, activated_at, body FROM site_release_history
            WHERE site_id=? ORDER BY history_id DESC LIMIT ?
            """,
            (site_id, limit),
        ).fetchall()
        return [
            {
                "release_reference_id": r["release_reference_id"],
                "activated_at": r["activated_at"],
                "release": _json_loads(r["body"]),
            }
            for r in rows
        ]

    @staticmethod
    def _release_from_dict(data: Dict[str, Any]) -> SiteReleaseReference:
        caps_in = data.get("capabilities") or {}
        capabilities: Dict[str, CapabilityBinding] = {}
        for name, block in caps_in.items():
            if not isinstance(block, dict):
                continue
            capabilities[str(name)] = CapabilityBinding(
                policy_ref=str(block.get("policy_ref") or ""),
                content_digest=str(block.get("content_digest") or ""),
                policy_content=dict(block.get("policy_content") or {}),
            )
        return SiteReleaseReference(
            site_id=str(data.get("site_id") or ""),
            release_reference_id=str(data.get("release_reference_id") or ""),
            capabilities=capabilities,
            paused=bool(data.get("paused")),
            rolled_back_from=data.get("rolled_back_from"),
        )

    def save_draft(self, draft: PolicyChangeDraft) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO policy_drafts (draft_id, body, status) VALUES (?,?,?)",
                (draft.draft_id, _json_dumps(draft.to_dict()), draft.status.value),
            )

    def get_draft(self, draft_id: str) -> Optional[PolicyChangeDraft]:
        row = self.conn.execute(
            "SELECT body FROM policy_drafts WHERE draft_id=?",
            (draft_id,),
        ).fetchone()
        if not row:
            return None
        return self._draft_from_dict(_json_loads(row["body"]))

    def list_drafts(self, *, status: Optional[DraftStatus] = None) -> List[PolicyChangeDraft]:
        if status:
            rows = self.conn.execute(
                "SELECT body FROM policy_drafts WHERE status=? ORDER BY draft_id",
                (status.value,),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT body FROM policy_drafts ORDER BY draft_id").fetchall()
        return [self._draft_from_dict(_json_loads(r["body"])) for r in rows]

    @staticmethod
    def _draft_from_dict(data: Dict[str, Any]) -> PolicyChangeDraft:
        return PolicyChangeDraft(
            draft_id=str(data["draft_id"]),
            site_ids=list(data.get("site_ids") or []),
            capability=str(data["capability"]),
            proposed_content=dict(data.get("proposed_content") or {}),
            status=DraftStatus(str(data.get("status") or DraftStatus.DRAFT.value)),
            author_id=str(data.get("author_id") or ""),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            content_digest=str(data.get("content_digest") or ""),
            policy_ref=str(data.get("policy_ref") or ""),
            migration_rule=str(data.get("migration_rule") or ""),
            scheduled_activation_at=data.get("scheduled_activation_at"),
            approved_by=data.get("approved_by"),
            approved_at=data.get("approved_at"),
            activation_release_id=data.get("activation_release_id"),
            preview_snapshot=data.get("preview_snapshot"),
            dependency_notes=list(data.get("dependency_notes") or []),
        )

    def find_conflicting_draft(
        self,
        site_ids: List[str],
        capability: str,
        exclude_draft_id: Optional[str] = None,
    ) -> Optional[PolicyChangeDraft]:
        active_statuses = {
            DraftStatus.DRAFT.value,
            DraftStatus.PENDING_APPROVAL.value,
            DraftStatus.APPROVED.value,
            DraftStatus.ACTIVATING.value,
            DraftStatus.PENDING_RECONCILIATION.value,
        }
        for draft in self.list_drafts():
            if exclude_draft_id and draft.draft_id == exclude_draft_id:
                continue
            if draft.status.value not in active_statuses:
                continue
            if draft.capability != capability:
                continue
            if set(draft.site_ids) & set(site_ids):
                return draft
        return None

    def save_pending_activation(self, site_id: str, draft_id: str, body: Dict[str, Any]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO pending_activation (site_id, draft_id, body) VALUES (?,?,?)",
                (site_id, draft_id, _json_dumps(body)),
            )

    def clear_pending_activation(self, site_id: str, draft_id: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM pending_activation WHERE site_id=? AND draft_id=?",
                (site_id, draft_id),
            )

    def list_pending_activations(self, site_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if site_id:
            rows = self.conn.execute(
                "SELECT site_id, draft_id, body FROM pending_activation WHERE site_id=?",
                (site_id,),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT site_id, draft_id, body FROM pending_activation").fetchall()
        return [
            {
                "site_id": r["site_id"],
                "draft_id": r["draft_id"],
                "pending": _json_loads(r["body"]),
            }
            for r in rows
        ]

    def pin_artifact(self, pin: ArtifactPolicyPin) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO artifact_pins (artifact_kind, artifact_id, body)
                VALUES (?,?,?)
                """,
                (pin.artifact_kind, pin.artifact_id, _json_dumps(pin.to_dict())),
            )

    def get_artifact_pin(self, artifact_kind: str, artifact_id: str) -> Optional[ArtifactPolicyPin]:
        row = self.conn.execute(
            "SELECT body FROM artifact_pins WHERE artifact_kind=? AND artifact_id=?",
            (artifact_kind, artifact_id),
        ).fetchone()
        if not row:
            return None
        data = _json_loads(row["body"])
        return ArtifactPolicyPin(
            artifact_kind=str(data["artifact_kind"]),
            artifact_id=str(data["artifact_id"]),
            site_id=str(data["site_id"]),
            release_reference_id=str(data["release_reference_id"]),
            capability=str(data["capability"]),
            policy_ref=str(data["policy_ref"]),
            policy_version_label=str(data["policy_version_label"]),
            pinned_at=str(data["pinned_at"]),
        )

    def save_replay_checkpoint_policy(self, checkpoint_id: str, body: Dict[str, Any]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO replay_checkpoints (checkpoint_id, body) VALUES (?,?)",
                (checkpoint_id, _json_dumps(body)),
            )

    def get_replay_checkpoint_policy(self, checkpoint_id: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT body FROM replay_checkpoints WHERE checkpoint_id=?",
            (checkpoint_id,),
        ).fetchone()
        return _json_loads(row["body"]) if row else None

    def seed_baseline_if_empty(self, bindings: Dict[str, Any]) -> None:
        count = self.conn.execute("SELECT COUNT(*) AS c FROM site_release_active").fetchone()["c"]
        if int(count) > 0:
            return
        activated_at = "baseline-seed"
        for site_id, block in bindings.items():
            release = SiteReleaseReference(
                site_id=str(site_id),
                release_reference_id=str(block.get("release_reference_id") or f"baseline.{site_id}"),
                capabilities={
                    k: CapabilityBinding(
                        policy_ref=str(v.get("policy_ref") or ""),
                        content_digest=str(v.get("content_digest") or ""),
                    )
                    for k, v in (block.get("capabilities") or {}).items()
                    if isinstance(v, dict)
                },
            )
            self.save_active_release(release, activated_at=activated_at)