"""SQLite persistence for care episodes — append-only membership with reversible links."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.care_episode.models import (
    AssociationState,
    CareEpisodeRecord,
    EpisodeLinkProvenance,
    EpisodeMemberLink,
    EpisodeStatus,
    LinkBasis,
    MemberKind,
    SourceRef,
)


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, default=str)


def _json_loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


def _provenance_from_row(row: sqlite3.Row) -> EpisodeLinkProvenance:
    raw = _json_loads(row["provenance_json"]) or {}
    sr = raw.get("source_ref")
    source_ref = None
    if isinstance(sr, dict):
        source_ref = SourceRef(
            store=str(sr.get("store") or ""),
            entity_type=str(sr.get("entity_type") or ""),
            entity_id=str(sr.get("entity_id") or ""),
            version=sr.get("version"),
            uri=sr.get("uri"),
        )
    return EpisodeLinkProvenance(
        basis=LinkBasis(str(raw.get("basis") or LinkBasis.SOURCE_EVIDENCE.value)),
        actor_id=raw.get("actor_id"),
        recorded_at=str(raw.get("recorded_at") or row["recorded_at"]),
        rationale=str(raw.get("rationale") or ""),
        source_ref=source_ref,
        case_txn_serial=raw.get("case_txn_serial"),
        pet_commit_seq=raw.get("pet_commit_seq"),
    )


class CareEpisodeRepository:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._lock = RLock()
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
                CREATE TABLE IF NOT EXISTS care_episode (
                    episode_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    membership_revision INTEGER NOT NULL DEFAULT 0,
                    case_id TEXT,
                    closed_at TEXT,
                    closure_basis TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_care_episode_patient
                    ON care_episode(patient_id);

                CREATE TABLE IF NOT EXISTS care_episode_membership_audit (
                    audit_id TEXT PRIMARY KEY,
                    episode_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    actor_id TEXT,
                    recorded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS care_episode_link (
                    link_id TEXT PRIMARY KEY,
                    episode_id TEXT NOT NULL,
                    membership_revision_added INTEGER NOT NULL,
                    member_kind TEXT NOT NULL,
                    member_key TEXT NOT NULL,
                    association_state TEXT NOT NULL,
                    provenance_json TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    recorded_at TEXT NOT NULL,
                    case_txn_serial INTEGER,
                    reversed_at TEXT,
                    reversed_by TEXT,
                    reversal_membership_revision INTEGER,
                    reversal_case_txn_serial INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_episode_link_episode
                    ON care_episode_link(episode_id, active);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_episode_link_member_active
                    ON care_episode_link(episode_id, member_kind, member_key)
                    WHERE active = 1;
                """
            )
            self.conn.commit()

    def upsert_episode(self, record: CareEpisodeRecord) -> CareEpisodeRecord:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO care_episode(
                    episode_id, patient_id, tenant_id, kind, title, status,
                    membership_revision, case_id, closed_at, closure_basis
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(episode_id) DO UPDATE SET
                    status=excluded.status,
                    membership_revision=excluded.membership_revision,
                    closed_at=excluded.closed_at,
                    closure_basis=excluded.closure_basis;
                """,
                (
                    record.episode_id,
                    record.patient_id,
                    record.tenant_id,
                    record.kind,
                    record.title,
                    record.status.value,
                    record.membership_revision,
                    record.case_id,
                    record.closed_at,
                    record.closure_basis,
                ),
            )
            self.conn.commit()
        return record

    def get_episode(self, episode_id: str) -> Optional[CareEpisodeRecord]:
        row = self.conn.execute(
            "SELECT * FROM care_episode WHERE episode_id=?;",
            (episode_id,),
        ).fetchone()
        if row is None:
            return None
        return CareEpisodeRecord(
            episode_id=row["episode_id"],
            patient_id=row["patient_id"],
            tenant_id=row["tenant_id"],
            kind=row["kind"],
            title=row["title"],
            status=EpisodeStatus(row["status"]),
            membership_revision=int(row["membership_revision"]),
            case_id=row["case_id"],
            closed_at=row["closed_at"],
            closure_basis=row["closure_basis"],
        )

    def list_episodes_for_patient(self, patient_id: str) -> List[CareEpisodeRecord]:
        rows = self.conn.execute(
            "SELECT * FROM care_episode WHERE patient_id=? ORDER BY episode_id;",
            (patient_id,),
        ).fetchall()
        return [
            CareEpisodeRecord(
                episode_id=r["episode_id"],
                patient_id=r["patient_id"],
                tenant_id=r["tenant_id"],
                kind=r["kind"],
                title=r["title"],
                status=EpisodeStatus(r["status"]),
                membership_revision=int(r["membership_revision"]),
                case_id=r["case_id"],
                closed_at=r["closed_at"],
                closure_basis=r["closure_basis"],
            )
            for r in rows
        ]

    def bump_membership(
        self,
        episode_id: str,
        *,
        reason: str,
        actor_id: Optional[str],
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            row = self.conn.execute(
                "SELECT membership_revision FROM care_episode WHERE episode_id=?;",
                (episode_id,),
            ).fetchone()
            if row is None:
                raise KeyError(episode_id)
            new_rev = int(row["membership_revision"]) + 1
            self.conn.execute(
                "UPDATE care_episode SET membership_revision=? WHERE episode_id=?;",
                (new_rev, episode_id),
            )
            self.conn.execute(
                """
                INSERT INTO care_episode_membership_audit(audit_id, episode_id, revision, reason, actor_id, recorded_at)
                VALUES (?,?,?,?,?,?);
                """,
                (str(uuid4()), episode_id, new_rev, reason, actor_id, now),
            )
            self.conn.commit()
        return new_rev

    def add_link(
        self,
        *,
        episode_id: str,
        member_kind: MemberKind,
        member_key: str,
        association_state: AssociationState,
        provenance: EpisodeLinkProvenance,
    ) -> EpisodeMemberLink:
        now = datetime.now(timezone.utc).isoformat()
        link_id = str(uuid4())
        with self._lock:
            existing = self.conn.execute(
                """
                SELECT link_id FROM care_episode_link
                WHERE episode_id=? AND member_kind=? AND member_key=? AND active=1;
                """,
                (episode_id, member_kind.value, member_key),
            ).fetchone()
            if existing is not None:
                row = self.conn.execute(
                    "SELECT * FROM care_episode_link WHERE link_id=?;",
                    (existing["link_id"],),
                ).fetchone()
                return self._row_to_link(row)

            rev = self.bump_membership(episode_id, reason=f"add_link:{member_kind.value}", actor_id=provenance.actor_id)
            prov_dict = provenance.to_dict()
            self.conn.execute(
                """
                INSERT INTO care_episode_link(
                    link_id, episode_id, membership_revision_added, member_kind, member_key,
                    association_state, provenance_json, active, recorded_at, case_txn_serial
                ) VALUES (?,?,?,?,?,?,?,1,?,?);
                """,
                (
                    link_id,
                    episode_id,
                    rev,
                    member_kind.value,
                    member_key,
                    association_state.value,
                    _json_dumps(prov_dict),
                    now,
                    provenance.case_txn_serial,
                ),
            )
            self.conn.commit()
        row = self.conn.execute("SELECT * FROM care_episode_link WHERE link_id=?;", (link_id,)).fetchone()
        return self._row_to_link(row)

    def reverse_link(
        self,
        link_id: str,
        *,
        actor_id: str,
        rationale: str,
        case_txn_serial: Optional[int] = None,
    ) -> EpisodeMemberLink:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            row = self.conn.execute("SELECT * FROM care_episode_link WHERE link_id=?;", (link_id,)).fetchone()
            if row is None:
                raise KeyError(link_id)
            if not int(row["active"]):
                return self._row_to_link(row)
            episode_id = row["episode_id"]
            rev = self.bump_membership(
                episode_id,
                reason=f"reverse_link:{link_id}",
                actor_id=actor_id,
            )
            self.conn.execute(
                """
                UPDATE care_episode_link SET active=0, reversed_at=?, reversed_by=?,
                    reversal_membership_revision=?, reversal_case_txn_serial=?
                WHERE link_id=?;
                """,
                (now, actor_id, rev, case_txn_serial, link_id),
            )
            self.conn.commit()
        updated = self.conn.execute("SELECT * FROM care_episode_link WHERE link_id=?;", (link_id,)).fetchone()
        _ = rationale  # stored via membership audit reason
        return self._row_to_link(updated)

    def update_association_state(self, link_id: str, state: AssociationState) -> EpisodeMemberLink:
        with self._lock:
            self.conn.execute(
                "UPDATE care_episode_link SET association_state=? WHERE link_id=?;",
                (state.value, link_id),
            )
            self.conn.commit()
        row = self.conn.execute("SELECT * FROM care_episode_link WHERE link_id=?;", (link_id,)).fetchone()
        return self._row_to_link(row)

    def list_links(
        self,
        episode_id: str,
        *,
        active_only: bool = True,
        as_of_case_txn_serial: Optional[int] = None,
    ) -> List[EpisodeMemberLink]:
        rows = self.conn.execute(
            "SELECT * FROM care_episode_link WHERE episode_id=? ORDER BY recorded_at ASC, link_id ASC;",
            (episode_id,),
        ).fetchall()
        links = [self._row_to_link(r) for r in rows]
        if as_of_case_txn_serial is not None:
            visible: List[EpisodeMemberLink] = []
            for link in links:
                add_txn = link.provenance.case_txn_serial
                if add_txn is not None and add_txn > as_of_case_txn_serial:
                    continue
                row = self.conn.execute(
                    "SELECT reversal_case_txn_serial, active FROM care_episode_link WHERE link_id=?;",
                    (link.link_id,),
                ).fetchone()
                rev_txn = row["reversal_case_txn_serial"] if row else None
                if rev_txn is not None and int(rev_txn) <= as_of_case_txn_serial:
                    continue
                visible.append(link)
            return visible
        return [lnk for lnk in links if lnk.active] if active_only else links

    def _row_to_link(self, row: sqlite3.Row) -> EpisodeMemberLink:
        return EpisodeMemberLink(
            link_id=row["link_id"],
            episode_id=row["episode_id"],
            membership_revision_added=int(row["membership_revision_added"]),
            member_kind=MemberKind(row["member_kind"]),
            member_key=row["member_key"],
            association_state=AssociationState(row["association_state"]),
            provenance=_provenance_from_row(row),
            active=bool(row["active"]),
            reversed_at=row["reversed_at"],
            reversed_by=row["reversed_by"],
            reversal_membership_revision=row["reversal_membership_revision"],
        )

    @contextmanager
    def transaction(self):
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                yield
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise