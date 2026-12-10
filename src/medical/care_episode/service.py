"""Care episode service — stable identity, versioned membership, timeline projection."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from src.medical.care_episode.models import (
    AssociationState,
    CareEpisodeRecord,
    EpisodeLinkProvenance,
    EpisodeStatus,
    LinkBasis,
    MemberKind,
    SourceRef,
)
from src.medical.care_episode.projector import build_timeline
from src.medical.care_episode.repository import CareEpisodeRepository
from src.medical.case.service import get_medx_case_store
from src.medical.follow_up.service import FollowUpInboxService


def resolve_care_episode_db_path() -> Path:
    override = (os.environ.get("S3M_MEDX_CARE_EPISODE_DB") or "").strip()
    if override:
        return Path(override)
    return Path("data/medical/medx_care_episode.db")


class CareEpisodeService:
    def __init__(
        self,
        repository: CareEpisodeRepository,
        *,
        follow_up: Optional[FollowUpInboxService] = None,
    ) -> None:
        self._repo = repository
        self._follow_up = follow_up

    def ensure_episode(
        self,
        *,
        episode_id: str,
        patient_id: str,
        tenant_id: str,
        kind: str,
        title: str,
        case_id: Optional[str] = None,
    ) -> CareEpisodeRecord:
        existing = self._repo.get_episode(episode_id)
        if existing is not None:
            return existing
        record = CareEpisodeRecord(
            episode_id=episode_id,
            patient_id=patient_id,
            tenant_id=tenant_id,
            kind=kind,
            title=title,
            status=EpisodeStatus.OPEN,
            membership_revision=0,
            case_id=case_id,
        )
        return self._repo.upsert_episode(record)

    def link_member(
        self,
        *,
        episode_id: str,
        member_kind: MemberKind,
        member_key: str,
        association_state: AssociationState,
        basis: LinkBasis,
        rationale: str,
        actor_id: Optional[str] = None,
        source_ref: Optional[SourceRef] = None,
        case_txn_serial: Optional[int] = None,
        pet_commit_seq: Optional[int] = None,
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        provenance = EpisodeLinkProvenance(
            basis=basis,
            actor_id=actor_id,
            recorded_at=now,
            rationale=rationale,
            source_ref=source_ref,
            case_txn_serial=case_txn_serial,
            pet_commit_seq=pet_commit_seq,
        )
        link = self._repo.add_link(
            episode_id=episode_id,
            member_kind=member_kind,
            member_key=member_key,
            association_state=association_state,
            provenance=provenance,
        )
        ep = self._repo.get_episode(episode_id)
        return {"episode": ep.to_dict() if ep else None, "link": link.to_dict()}

    def reverse_link(
        self,
        link_id: str,
        *,
        actor_id: str,
        rationale: str,
        case_txn_serial: Optional[int] = None,
    ) -> Dict[str, Any]:
        link = self._repo.reverse_link(
            link_id,
            actor_id=actor_id,
            rationale=rationale,
            case_txn_serial=case_txn_serial,
        )
        ep = self._repo.get_episode(link.episode_id)
        return {"episode": ep.to_dict() if ep else None, "link": link.to_dict()}

    def confirm_association(self, link_id: str, *, actor_id: str) -> Dict[str, Any]:
        link = self._repo.update_association_state(link_id, AssociationState.CONFIRMED)
        self._repo.bump_membership(link.episode_id, reason="confirm_association", actor_id=actor_id)
        return {"link": link.to_dict()}

    def mark_episode_closed(self, episode_id: str, *, basis: str) -> CareEpisodeRecord:
        ep = self._repo.get_episode(episode_id)
        if ep is None:
            raise KeyError(episode_id)
        closed = CareEpisodeRecord(
            episode_id=ep.episode_id,
            patient_id=ep.patient_id,
            tenant_id=ep.tenant_id,
            kind=ep.kind,
            title=ep.title,
            status=EpisodeStatus.CLOSED,
            membership_revision=ep.membership_revision,
            case_id=ep.case_id,
            closed_at=datetime.now(timezone.utc).isoformat(),
            closure_basis=basis,
        )
        return self._repo.upsert_episode(closed)

    def timeline(
        self,
        episode_id: str,
        *,
        denied_sources: Optional[Set[str]] = None,
    ) -> Dict[str, Any]:
        ep = self._repo.get_episode(episode_id)
        if ep is None:
            raise KeyError(episode_id)
        links = self._repo.list_links(episode_id, active_only=True)
        return self._project(ep, links, denied_sources=denied_sources).to_dict()

    def timeline_at_case_checkpoint(
        self,
        episode_id: str,
        checkpoint_id: str,
        *,
        denied_sources: Optional[Set[str]] = None,
    ) -> Dict[str, Any]:
        ep = self._repo.get_episode(episode_id)
        if ep is None:
            raise KeyError(episode_id)
        case_store = get_medx_case_store()
        row = case_store._conn.execute(
            "SELECT txn_serial FROM medx_checkpoint WHERE checkpoint_id=?;",
            (checkpoint_id,),
        ).fetchone()
        if row is None:
            raise KeyError(checkpoint_id)
        fence = int(row["txn_serial"])
        links = self._repo.list_links(episode_id, active_only=False, as_of_case_txn_serial=fence)
        projected = self._project(ep, links, denied_sources=denied_sources)
        out = projected.to_dict()
        out["checkpoint_fence"] = {"checkpoint_id": checkpoint_id, "txn_serial": fence}
        return out

    def _project(
        self,
        episode: CareEpisodeRecord,
        links: List[Any],
        *,
        denied_sources: Optional[Set[str]] = None,
    ):
        obligations: Dict[str, Dict[str, Any]] = {}
        encounter_status: Dict[str, str] = {}
        follow_up = self._follow_up
        if follow_up is None:
            from src.medical.follow_up.service import get_follow_up_inbox_service

            follow_up = get_follow_up_inbox_service()
        for link in links:
            if link.member_kind == MemberKind.OBLIGATION:
                try:
                    obligations[link.member_key] = follow_up.get_obligation(link.member_key)
                except Exception:
                    pass
        for link in links:
            if link.member_kind == MemberKind.ENCOUNTER:
                encounter_status[link.member_key] = "finished"
        return build_timeline(
            episode,
            links,
            obligations_by_id=obligations,
            encounter_status_by_id=encounter_status,
            grants_denied_sources=denied_sources,
        )

    def list_for_patient(self, patient_id: str) -> List[Dict[str, Any]]:
        return [ep.to_dict() for ep in self._repo.list_episodes_for_patient(patient_id)]


def build_care_episode_service(
    *,
    db_path: Optional[str] = None,
    follow_up: Optional[FollowUpInboxService] = None,
) -> CareEpisodeService:
    path = db_path or str(resolve_care_episode_db_path())
    repo = CareEpisodeRepository(path)
    # follow_up resolved lazily at projection time so tests can repoint S3M_MEDX_FOLLOW_UP_DB.
    return CareEpisodeService(repo, follow_up=follow_up)


@lru_cache(maxsize=1)
def get_care_episode_service() -> CareEpisodeService:
    return build_care_episode_service()


def clear_care_episode_service_cache() -> None:
    get_care_episode_service.cache_clear()  # type: ignore[attr-defined]