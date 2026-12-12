"""Retention engine — dry-run purge jobs with deletion certificates on the audit chain."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import yaml

from src.medical.lifecycle.inventory import InventoryStoreEntry, load_data_inventory
from src.medical.lifecycle.legal_hold import LegalHoldService
from src.medical.platform_hooks import append_audit

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_RULES = _REPO / "configs" / "medical" / "retention_rules.yaml"


@dataclass(frozen=True)
class RetentionRule:
    rule_id: str
    description: str
    min_retention_days: Optional[int] = None
    ttl_days: Optional[int] = None
    confirm_with_counsel: bool = False
    purge_strategy: str = "delete_after_hold_clear"
    data_classes: Sequence[str] = field(default_factory=list)
    store_policy: Optional[str] = None


@dataclass
class PurgeCandidate:
    store_id: str
    record_id: str
    tenant_id: Optional[str]
    patient_id: Optional[str]
    reason: str
    held: bool = False


@dataclass
class PurgeReport:
    dry_run: bool
    store_id: str
    rule_id: str
    scanned: int
    eligible: int
    skipped_legal_hold: int
    deleted_ids: List[str] = field(default_factory=list)
    restricted_ids: List[str] = field(default_factory=list)
    deletion_certificate_hash: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "store_id": self.store_id,
            "rule_id": self.rule_id,
            "scanned": self.scanned,
            "eligible": self.eligible,
            "skipped_legal_hold": self.skipped_legal_hold,
            "deleted_count": len(self.deleted_ids),
            "restricted_count": len(self.restricted_ids),
            "deletion_certificate_hash": self.deletion_certificate_hash,
            "draft_notice": "DRAFT — clinician review required",
        }


def load_retention_rules(path: Path | None = None) -> Dict[str, RetentionRule]:
    rules_path = path or _DEFAULT_RULES
    raw = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    out: Dict[str, RetentionRule] = {}
    for rule_id, body in (raw.get("rules") or {}).items():
        out[str(rule_id)] = RetentionRule(
            rule_id=str(rule_id),
            description=str(body.get("description") or ""),
            min_retention_days=body.get("min_retention_days"),
            ttl_days=body.get("ttl_days"),
            confirm_with_counsel=bool(body.get("confirm_with_counsel")),
            purge_strategy=str(body.get("purge_strategy") or "delete_after_hold_clear"),
            data_classes=list(body.get("data_classes") or []),
            store_policy=body.get("store_policy"),
        )
    return out


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _deletion_certificate(deleted_ids: Sequence[str]) -> str:
    digest = hashlib.sha256()
    for rid in sorted(deleted_ids):
        digest.update(rid.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


class RetentionEngine:
    """Applies retention policies to lifecycle-managed purge queues (synthetic pilots)."""

    def __init__(
        self,
        *,
        hold_service: Optional[LegalHoldService] = None,
        inventory_path: Path | None = None,
        rules_path: Path | None = None,
    ) -> None:
        self._inventory = load_data_inventory(inventory_path)
        self._rules = load_retention_rules(rules_path)
        self._holds = hold_service or LegalHoldService()

    def rule_for_store(self, store: InventoryStoreEntry) -> Optional[RetentionRule]:
        return self._rules.get(store.retention_rule_id)

    def list_store_entries(self) -> List[InventoryStoreEntry]:
        return list(self._inventory.stores)

    def evaluate_candidates(
        self,
        store_id: str,
        candidates: Sequence[PurgeCandidate],
        *,
        as_of: Optional[datetime] = None,
    ) -> PurgeReport:
        store = next((s for s in self._inventory.stores if s.id == store_id), None)
        if store is None:
            raise ValueError(f"unknown store_id {store_id}")
        rule = self.rule_for_store(store)
        if rule is None:
            raise ValueError(f"no retention rule {store.retention_rule_id}")

        if rule.store_policy == "never":
            return PurgeReport(
                dry_run=True,
                store_id=store_id,
                rule_id=rule.rule_id,
                scanned=len(candidates),
                eligible=0,
                skipped_legal_hold=0,
            )

        now = as_of or _utc_now()
        eligible: List[PurgeCandidate] = []
        held = 0
        for cand in candidates:
            if self._holds.is_held(
                tenant_id=cand.tenant_id,
                patient_id=cand.patient_id,
                case_id=None,
            ):
                held += 1
                continue
            eligible.append(cand)

        report = PurgeReport(
            dry_run=True,
            store_id=store_id,
            rule_id=rule.rule_id,
            scanned=len(candidates),
            eligible=len(eligible),
            skipped_legal_hold=held,
        )
        if rule.purge_strategy == "restrict_then_delete":
            report.restricted_ids = [c.record_id for c in eligible]
        else:
            report.deleted_ids = [c.record_id for c in eligible]
        report.deletion_certificate_hash = _deletion_certificate(report.deleted_ids)
        _ = now  # hook for future age-based filtering from store cursors
        return report

    def run_purge(
        self,
        store_id: str,
        candidates: Sequence[PurgeCandidate],
        *,
        dry_run: bool = True,
    ) -> PurgeReport:
        report = self.evaluate_candidates(store_id, candidates)
        report.dry_run = dry_run
        if dry_run:
            append_audit(
                "lifecycle",
                "retention_dry_run",
                report.to_dict(),
            )
            return report

        cert_hash = report.deletion_certificate_hash or _deletion_certificate(report.deleted_ids)
        append_audit(
            "lifecycle",
            "retention_purge_certificate",
            {
                "store_id": store_id,
                "rule_id": report.rule_id,
                "deleted_count": len(report.deleted_ids),
                "restricted_count": len(report.restricted_ids),
                "deletion_certificate_hash": cert_hash,
            },
        )
        report.deletion_certificate_hash = cert_hash
        return report


def retention_cutoff(rule: RetentionRule, *, now: Optional[datetime] = None) -> Optional[datetime]:
    """Mission planning helper — earliest datetime eligible for purge under min retention."""
    anchor = now or _utc_now()
    if rule.ttl_days is not None:
        return anchor - timedelta(days=int(rule.ttl_days))
    if rule.min_retention_days is not None:
        return anchor - timedelta(days=int(rule.min_retention_days))
    return None
