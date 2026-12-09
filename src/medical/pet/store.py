"""SQLite patient evidence profile store — separate from S3M operational persistence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import sqlite3
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Optional

from src.medical.pet.canonical import CANONICALIZATION_VERSION, semantic_digest
from src.medical.pet.errors import (
    MedxPetConflictError,
    MedxPetForbiddenError,
    MedxPetNotFoundError,
    MedxPetStaleWriteError,
    MedxPetValidationError,
)
from src.medical.pet.schema import CURRENT_SCHEMA_VERSION, MIGRATIONS


DEFAULT_PROFILE_DB = Path("data/medx_patient_profile.db")
_WRITE_CONTENTION_ATTEMPTS = 5
_WRITE_CONTENTION_BASE_SLEEP_S = 0.02


@dataclass(frozen=True)
class ClinicalTime:
    """Preserves precision and distinguishes missing vs inferred clinical effective time."""

    effective_time: Optional[str]
    precision: str  # missing | date | datetime | instant
    inferred: bool


@dataclass(frozen=True)
class IntakeResult:
    outcome: str  # accepted | duplicate | pending | conflicting
    revision_id: Optional[str]
    commit_seq: Optional[int]
    conflict_id: Optional[int] = None
    detail: Optional[str] = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PatientEvidenceStore:
    """Durable MEDX evidence twin with immutable revisions and commit-ordered replay."""

    def __init__(self, db_path: str | Path = DEFAULT_PROFILE_DB) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._connection = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._configure()
        self._migrate()

    def _configure(self) -> None:
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys=ON;")
            self._connection.execute("PRAGMA journal_mode=WAL;")
            self._connection.execute("PRAGMA synchronous=NORMAL;")
            self._connection.execute("PRAGMA busy_timeout=5000;")

    def _read_schema_version(self) -> int:
        try:
            row = self._connection.execute(
                "SELECT version FROM schema_meta WHERE id = 1;"
            ).fetchone()
            return int(row["version"]) if row else 0
        except sqlite3.OperationalError:
            return 0

    def _migrate(self) -> None:
        with self._lock:
            current = self._read_schema_version()
            while current < CURRENT_SCHEMA_VERSION:
                next_ver = current + 1
                stmts = MIGRATIONS.get(next_ver)
                if not stmts:
                    raise RuntimeError(f"missing migration for schema version {next_ver}")
                for stmt in stmts:
                    self._connection.execute(stmt)
                if current == 0:
                    self._connection.execute(
                        "INSERT INTO schema_meta (id, version) VALUES (1, ?);",
                        (next_ver,),
                    )
                else:
                    self._connection.execute(
                        "UPDATE schema_meta SET version = ? WHERE id = 1;",
                        (next_ver,),
                    )
                current = next_ver
            self._connection.commit()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _retry_write(self, fn: Any) -> Any:
        last: Optional[BaseException] = None
        for attempt in range(_WRITE_CONTENTION_ATTEMPTS):
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                last = exc
                time.sleep(_WRITE_CONTENTION_BASE_SLEEP_S * (2**attempt))
        if last:
            raise MedxPetConflictError(f"database write contention exceeded retries: {last}") from last
        raise MedxPetConflictError("database write failed")

    def _next_commit_seq(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "UPDATE global_commit_seq SET next_value = next_value + 1 WHERE id = 1 RETURNING next_value - 1 AS seq;"
        ).fetchone()
        if row:
            return int(row["seq"])
        # Fallback when global_commit_seq not yet migrated (tests upgrading in-process).
        bases = []
        for table in ("source_revisions", "finding_revisions", "clinician_reviews"):
            try:
                r = conn.execute(f"SELECT COALESCE(MAX(commit_seq), 0) AS n FROM {table};").fetchone()
                bases.append(int(r["n"]))
            except sqlite3.OperationalError:
                continue
        return max(bases or [0]) + 1

    def ensure_patient(self, *, tenant_id: str, patient_id: str) -> None:
        with self._lock:
            self._connection.execute(
                """
                INSERT OR IGNORE INTO medx_patients (tenant_id, patient_id, created_at)
                VALUES (?, ?, ?);
                """,
                (tenant_id, patient_id, _utc_now()),
            )
            self._connection.commit()

    def register_source_authority(
        self,
        *,
        tenant_id: str,
        source_namespace: str,
        resource_type: str,
        precedence_rank: int,
    ) -> None:
        with self._lock:
            commit = self._next_commit_seq(self._connection)
            self._connection.execute(
                """
                INSERT INTO source_authority (tenant_id, source_namespace, resource_type, precedence_rank, snapshot_commit)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, source_namespace, resource_type)
                DO UPDATE SET precedence_rank=excluded.precedence_rank, snapshot_commit=excluded.snapshot_commit;
                """,
                (tenant_id, source_namespace, resource_type, precedence_rank, commit),
            )
            self._connection.commit()

    def _get_binding_id(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        source_namespace: str,
        resource_type: str,
        upstream_id: str,
    ) -> Optional[int]:
        row = conn.execute(
            """
            SELECT binding_id, patient_id FROM source_bindings
            WHERE tenant_id=? AND source_namespace=? AND resource_type=? AND upstream_id=?;
            """,
            (tenant_id, source_namespace, resource_type, upstream_id),
        ).fetchone()
        if not row:
            return None
        return int(row["binding_id"])

    def _bind_source_locked(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        patient_id: str,
        source_namespace: str,
        resource_type: str,
        upstream_id: str,
    ) -> int:
        existing = conn.execute(
            """
            SELECT binding_id, patient_id FROM source_bindings
            WHERE tenant_id=? AND source_namespace=? AND resource_type=? AND upstream_id=?;
            """,
            (tenant_id, source_namespace, resource_type, upstream_id),
        ).fetchone()
        if existing:
            if str(existing["patient_id"]) != patient_id:
                raise MedxPetForbiddenError("source binding already assigned to a different patient")
            return int(existing["binding_id"])
        cur = conn.execute(
            """
            INSERT INTO source_bindings
            (tenant_id, source_namespace, resource_type, upstream_id, patient_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (tenant_id, source_namespace, resource_type, upstream_id, patient_id, _utc_now()),
        )
        return int(cur.lastrowid)

    def bind_source_to_patient(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        source_namespace: str,
        resource_type: str,
        upstream_id: str,
    ) -> int:
        self.ensure_patient(tenant_id=tenant_id, patient_id=patient_id)

        def _write() -> int:
            with self._lock:
                binding_id = self._bind_source_locked(
                    self._connection,
                    tenant_id=tenant_id,
                    patient_id=patient_id,
                    source_namespace=source_namespace,
                    resource_type=resource_type,
                    upstream_id=upstream_id,
                )
                self._connection.commit()
                return binding_id

        return int(self._retry_write(_write))

    def intake_revision(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        source_namespace: str,
        resource_type: str,
        upstream_id: str,
        payload: Any,
        upstream_version: Optional[str] = None,
        clinical_time: Optional[ClinicalTime] = None,
        predecessor_upstream_version: Optional[str] = None,
        predecessor_revision_id: Optional[str] = None,
        amended: bool = False,
    ) -> IntakeResult:
        digest = semantic_digest(payload)
        ct = clinical_time or ClinicalTime(None, "missing", False)

        def _write() -> IntakeResult:
            with self._lock:
                conn = self._connection
                self.ensure_patient(tenant_id=tenant_id, patient_id=patient_id)
                binding_id = self._bind_source_locked(
                    conn,
                    tenant_id=tenant_id,
                    patient_id=patient_id,
                    source_namespace=source_namespace,
                    resource_type=resource_type,
                    upstream_id=upstream_id,
                )
                payload_json = json.dumps(payload, ensure_ascii=True, sort_keys=True, default=str)

                if upstream_version is not None:
                    row = conn.execute(
                        """
                        SELECT revision_id, semantic_digest FROM source_revisions
                        WHERE binding_id=? AND upstream_version=?;
                        """,
                        (binding_id, upstream_version),
                    ).fetchone()
                    if row:
                        if str(row["semantic_digest"]) == digest:
                            return IntakeResult(
                                outcome="duplicate",
                                revision_id=str(row["revision_id"]),
                                commit_seq=None,
                                detail="identical content under existing version",
                            )
                        commit_seq = self._next_commit_seq(conn)
                        cur = conn.execute(
                            """
                            INSERT INTO version_conflicts
                            (binding_id, upstream_version, existing_revision_id, attempted_digest,
                             attempted_payload_json, recorded_at, commit_seq)
                            VALUES (?, ?, ?, ?, ?, ?, ?);
                            """,
                            (
                                binding_id,
                                upstream_version,
                                row["revision_id"],
                                digest,
                                payload_json,
                                _utc_now(),
                                commit_seq,
                            ),
                        )
                        conn.commit()
                        return IntakeResult(
                            outcome="conflicting",
                            revision_id=str(row["revision_id"]),
                            commit_seq=commit_seq,
                            conflict_id=int(cur.lastrowid),
                            detail="different content under same upstream version",
                        )
                else:
                    row = conn.execute(
                        """
                        SELECT revision_id FROM source_revisions
                        WHERE binding_id=? AND upstream_version IS NULL AND semantic_digest=?;
                        """,
                        (binding_id, digest),
                    ).fetchone()
                    if row:
                        return IntakeResult(
                            outcome="duplicate",
                            revision_id=str(row["revision_id"]),
                            commit_seq=None,
                            detail="unversioned duplicate digest",
                        )

                commit_seq = self._next_commit_seq(conn)
                revision_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO source_revisions (
                        revision_id, binding_id, tenant_id, patient_id, upstream_version,
                        payload_json, semantic_digest, canonicalization_version,
                        clinical_effective_time, clinical_time_precision, clinical_time_inferred,
                        medx_accepted_at, commit_seq, amended, intake_outcome
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        revision_id,
                        binding_id,
                        tenant_id,
                        patient_id,
                        upstream_version,
                        payload_json,
                        digest,
                        CANONICALIZATION_VERSION,
                        ct.effective_time,
                        ct.precision,
                        1 if ct.inferred else 0,
                        _utc_now(),
                        commit_seq,
                        1 if amended else 0,
                        "accepted",
                    ),
                )

                pending = False
                pred_id: Optional[str] = None
                if predecessor_revision_id:
                    pred_row = conn.execute(
                        "SELECT revision_id FROM source_revisions WHERE revision_id=?;",
                        (predecessor_revision_id,),
                    ).fetchone()
                    if pred_row:
                        pred_id = str(pred_row["revision_id"])
                    else:
                        pending = True
                        conn.execute(
                            """
                            INSERT INTO pending_predecessor_links (revision_id, missing_predecessor_token)
                            VALUES (?, ?);
                            """,
                            (revision_id, predecessor_revision_id),
                        )
                elif predecessor_upstream_version:
                    pred_row = conn.execute(
                        """
                        SELECT revision_id FROM source_revisions
                        WHERE binding_id=? AND upstream_version=?;
                        """,
                        (binding_id, predecessor_upstream_version),
                    ).fetchone()
                    if pred_row:
                        pred_id = str(pred_row["revision_id"])
                    else:
                        pending = True
                        conn.execute(
                            """
                            INSERT INTO pending_predecessor_links (revision_id, missing_predecessor_token)
                            VALUES (?, ?);
                            """,
                            (revision_id, f"upstream:{predecessor_upstream_version}"),
                        )

                if pred_id:
                    conn.execute(
                        """
                        INSERT INTO revision_predecessors (revision_id, predecessor_revision_id)
                        VALUES (?, ?);
                        """,
                        (revision_id, pred_id),
                    )

                outcome = "pending" if pending else "accepted"
                if outcome == "accepted":
                    self._resolve_chains_locked(conn, binding_id=binding_id)
                    self._select_head_locked(conn, binding_id=binding_id, commit_seq=commit_seq)
                else:
                    conn.execute(
                        "UPDATE source_revisions SET intake_outcome=? WHERE revision_id=?;",
                        ("pending", revision_id),
                    )

                conn.commit()
                return IntakeResult(
                    outcome=outcome,
                    revision_id=revision_id,
                    commit_seq=commit_seq,
                    detail=None if not pending else "awaiting predecessor revision",
                )

        return self._retry_write(_write)

    def _resolve_chains_locked(self, conn: sqlite3.Connection, *, binding_id: int) -> None:
        pending_rows = conn.execute(
            """
            SELECT sr.revision_id, ppl.missing_predecessor_token
            FROM source_revisions sr
            JOIN pending_predecessor_links ppl ON ppl.revision_id = sr.revision_id
            WHERE sr.binding_id=?;
            """,
            (binding_id,),
        ).fetchall()
        for row in pending_rows:
            token = str(row["missing_predecessor_token"])
            pred_id: Optional[str] = None
            if token.startswith("upstream:"):
                ver = token.split(":", 1)[1]
                pred = conn.execute(
                    """
                    SELECT revision_id FROM source_revisions
                    WHERE binding_id=? AND upstream_version=?;
                    """,
                    (binding_id, ver),
                ).fetchone()
                if pred:
                    pred_id = str(pred["revision_id"])
            else:
                pred = conn.execute(
                    "SELECT revision_id FROM source_revisions WHERE revision_id=?;",
                    (token,),
                ).fetchone()
                if pred:
                    pred_id = str(pred["revision_id"])
            if not pred_id:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO revision_predecessors (revision_id, predecessor_revision_id)
                VALUES (?, ?);
                """,
                (row["revision_id"], pred_id),
            )
            conn.execute(
                "DELETE FROM pending_predecessor_links WHERE revision_id=? AND missing_predecessor_token=?;",
                (row["revision_id"], token),
            )
            commit_seq = self._next_commit_seq(conn)
            conn.execute(
                """
                INSERT OR REPLACE INTO chain_resolutions (binding_id, revision_id, resolved_at_commit)
                VALUES (?, ?, ?);
                """,
                (binding_id, row["revision_id"], commit_seq),
            )
            conn.execute(
                "UPDATE source_revisions SET intake_outcome='accepted' WHERE revision_id=?;",
                (row["revision_id"],),
            )
            self._select_head_locked(conn, binding_id=binding_id, commit_seq=commit_seq)

    def _precedence_rank(
        self, conn: sqlite3.Connection, *, tenant_id: str, source_namespace: str, resource_type: str
    ) -> int:
        row = conn.execute(
            """
            SELECT precedence_rank FROM source_authority
            WHERE tenant_id=? AND source_namespace=? AND resource_type=?;
            """,
            (tenant_id, source_namespace, resource_type),
        ).fetchone()
        return int(row["precedence_rank"]) if row else 0

    def _select_head_locked(self, conn: sqlite3.Connection, *, binding_id: int, commit_seq: int) -> None:
        binding = conn.execute(
            "SELECT tenant_id, source_namespace, resource_type FROM source_bindings WHERE binding_id=?;",
            (binding_id,),
        ).fetchone()
        if not binding:
            return
        rank = self._precedence_rank(
            conn,
            tenant_id=str(binding["tenant_id"]),
            source_namespace=str(binding["source_namespace"]),
            resource_type=str(binding["resource_type"]),
        )
        revisions = conn.execute(
            """
            SELECT revision_id, commit_seq, clinical_effective_time, intake_outcome
            FROM source_revisions
            WHERE binding_id=? AND intake_outcome IN ('accepted', 'pending');
            """,
            (binding_id,),
        ).fetchall()
        candidates = [r for r in revisions if str(r["intake_outcome"]) == "accepted"]
        if not candidates:
            return

        def sort_key(row: sqlite3.Row) -> tuple[int, str, int]:
            clinical = str(row["clinical_effective_time"] or "")
            return (-rank, clinical, int(row["commit_seq"]))

        chosen = sorted(candidates, key=sort_key, reverse=True)[0]
        current = conn.execute(
            """
            SELECT revision_id FROM binding_head_history
            WHERE binding_id=? AND superseded_at_commit IS NULL
            ORDER BY history_id DESC LIMIT 1;
            """,
            (binding_id,),
        ).fetchone()
        if current and str(current["revision_id"]) == str(chosen["revision_id"]):
            return
        if current:
            conn.execute(
                """
                UPDATE binding_head_history SET superseded_at_commit=?
                WHERE binding_id=? AND superseded_at_commit IS NULL;
                """,
                (commit_seq, binding_id),
            )
        conn.execute(
            """
            INSERT INTO binding_head_history
            (binding_id, revision_id, commit_seq, superseded_at_commit, selection_reason)
            VALUES (?, ?, ?, NULL, ?);
            """,
            (
                binding_id,
                chosen["revision_id"],
                commit_seq,
                f"authority_rank={rank};clinical_then_commit_order",
            ),
        )

    def get_revision(self, *, tenant_id: str, revision_id: str) -> dict[str, Any]:
        row = self._connection.execute(
            "SELECT * FROM source_revisions WHERE revision_id=? AND tenant_id=?;",
            (revision_id, tenant_id),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError(f"revision {revision_id!r} not found")
        return self._revision_row_to_dict(row)

    def get_current_head(self, *, tenant_id: str, binding_id: int, as_of_commit: Optional[int] = None) -> Optional[dict[str, Any]]:
        with self._lock:
            if as_of_commit is None:
                row = self._connection.execute(
                    """
                    SELECT h.revision_id FROM binding_head_history h
                    JOIN source_bindings b ON b.binding_id = h.binding_id
                    WHERE h.binding_id=? AND b.tenant_id=? AND h.superseded_at_commit IS NULL
                    ORDER BY h.history_id DESC LIMIT 1;
                    """,
                    (binding_id, tenant_id),
                ).fetchone()
            else:
                row = self._connection.execute(
                    """
                    SELECT revision_id FROM binding_head_history
                    WHERE binding_id=? AND commit_seq <= ?
                    ORDER BY commit_seq DESC LIMIT 1;
                    """,
                    (binding_id, as_of_commit),
                ).fetchone()
            if not row:
                return None
            rev = self._connection.execute(
                "SELECT * FROM source_revisions WHERE revision_id=?;",
                (row["revision_id"],),
            ).fetchone()
            return self._revision_row_to_dict(rev) if rev else None

    def list_binding_revisions(self, *, tenant_id: str, binding_id: int) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            """
            SELECT * FROM source_revisions
            WHERE binding_id=? AND tenant_id=?
            ORDER BY commit_seq ASC;
            """,
            (binding_id, tenant_id),
        ).fetchall()
        return [self._revision_row_to_dict(r) for r in rows]

    def current_evidence_for_patient(
        self, *, tenant_id: str, patient_id: str, as_of_commit: Optional[int] = None
    ) -> list[dict[str, Any]]:
        bindings = self._connection.execute(
            """
            SELECT binding_id FROM source_bindings WHERE tenant_id=? AND patient_id=?;
            """,
            (tenant_id, patient_id),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for b in bindings:
            head = self.get_current_head(
                tenant_id=tenant_id, binding_id=int(b["binding_id"]), as_of_commit=as_of_commit
            )
            if head:
                pending = self._connection.execute(
                    """
                    SELECT COUNT(*) AS c FROM pending_predecessor_links ppl
                    JOIN source_revisions sr ON sr.revision_id = ppl.revision_id
                    WHERE sr.binding_id=?;
                    """,
                    (int(b["binding_id"]),),
                ).fetchone()
                head["chain_unresolved"] = int(pending["c"]) > 0 if pending else False
                out.append(head)
        return out

    def max_commit_seq(self) -> int:
        row = self._connection.execute(
            """
            SELECT MAX(v) AS m FROM (
              SELECT MAX(commit_seq) AS v FROM source_revisions
              UNION ALL SELECT MAX(commit_seq) FROM finding_revisions
              UNION ALL SELECT MAX(commit_seq) FROM clinician_reviews
            );
            """
        ).fetchone()
        return int(row["m"] or 0)

    @staticmethod
    def _revision_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        payload = json.loads(str(row["payload_json"]))
        return {
            "revision_id": str(row["revision_id"]),
            "binding_id": int(row["binding_id"]),
            "tenant_id": str(row["tenant_id"]),
            "patient_id": str(row["patient_id"]),
            "upstream_version": row["upstream_version"],
            "payload": payload,
            "semantic_digest": str(row["semantic_digest"]),
            "canonicalization_version": int(row["canonicalization_version"]),
            "clinical_effective_time": row["clinical_effective_time"],
            "clinical_time_precision": str(row["clinical_time_precision"]),
            "clinical_time_inferred": bool(int(row["clinical_time_inferred"])),
            "medx_accepted_at": str(row["medx_accepted_at"]),
            "commit_seq": int(row["commit_seq"]),
            "amended": bool(int(row["amended"])),
            "intake_outcome": str(row["intake_outcome"]),
        }

    # --- workflow tables (findings / reviews) accessed by workflow store layer ---

    @property
    def connection(self) -> sqlite3.Connection:
        return self._connection

    @property
    def lock(self) -> RLock:
        return self._lock