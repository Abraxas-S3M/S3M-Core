"""Load synthetic fixture slices into the integrative knowledge store (no network in tests)."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List

from src.medical.integrative.knowledge.config import IntegrativeKnowledgeConfig, load_integrative_knowledge_config
from src.medical.integrative.knowledge.models import (
    EmaHerbalStatus,
    IntegrativeKnowledgeFact,
    Provenance,
    SourceTier,
)
from src.medical.integrative.knowledge.store import IntegrativeKnowledgeStore

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "integrative_knowledge"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _provenance(
    *,
    source_id: str,
    record_id: str,
    url: str,
    licence: str,
    body: str,
    version: str = "fixture-slice",
    commercial_use: str = "unknown",
    attribution: str = "",
) -> Provenance:
    return Provenance(
        source_id=source_id,
        record_id=record_id,
        url=url,
        retrieved_at=_utc_now(),
        source_version=version,
        licence=licence,
        content_sha256=_sha256(body),
        commercial_use=commercial_use,
        attribution=attribution,
    )


def load_duke_fixture_slice(store: IntegrativeKnowledgeStore, cfg: IntegrativeKnowledgeConfig) -> int:
    scfg = cfg.sources["duke_phytochemical"]
    if not cfg.is_operable("duke_phytochemical"):
        return 0
    path = _FIXTURE_ROOT / "duke" / "ethnobotany_slice.csv"
    count = 0
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            plant = row["plant"]
            use = row["use"]
            body = f"{plant}: {use}"
            fact = IntegrativeKnowledgeFact(
                fact_id=f"duke:ethno:{row['id']}",
                source_id="duke_phytochemical",
                tier=SourceTier.T5,
                botanical_names=[plant, row.get("synonym") or ""],
                ingredient=row.get("ingredient") or plant,
                title=f"Ethnobotanical use — {plant}",
                body=body,
                provenance=_provenance(
                    source_id="duke_phytochemical",
                    record_id=row["id"],
                    url="https://phytochem.nal.usda.gov/",
                    licence=scfg.licence,
                    body=body,
                    commercial_use=scfg.commercial_use,
                    attribution=scfg.attribution,
                ),
                tags=["ethnobotany", "traditional_use"],
            )
            store.upsert_fact(fact)
            count += 1
    act_path = _FIXTURE_ROOT / "duke" / "activities_slice.csv"
    with act_path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            chem = row["chemical"]
            activity = row["activity"]
            plant = row["plant"]
            body = f"{chem} — {activity} (reported in Dr. Duke for {plant})"
            fact = IntegrativeKnowledgeFact(
                fact_id=f"duke:activity:{row['id']}",
                source_id="duke_phytochemical",
                tier=SourceTier.T4,
                botanical_names=[plant],
                ingredient=chem,
                title=f"Phytochemical activity — {chem}",
                body=body,
                provenance=_provenance(
                    source_id="duke_phytochemical",
                    record_id=row["id"],
                    url="https://phytochem.nal.usda.gov/",
                    licence=scfg.licence,
                    body=body,
                    commercial_use=scfg.commercial_use,
                    attribution=scfg.attribution,
                ),
                tags=["enzyme_activity", "mechanism_hint"],
                payload={
                    "target": row.get("target") or "",
                    "activity_type": activity,
                },
            )
            store.upsert_fact(fact)
            count += 1
    return count


def load_json_source(
    store: IntegrativeKnowledgeStore,
    cfg: IntegrativeKnowledgeConfig,
    *,
    source_id: str,
    fixture_name: str,
    tier: SourceTier,
) -> int:
    if not cfg.is_operable(source_id):
        return 0
    scfg = cfg.sources[source_id]
    path = _FIXTURE_ROOT / fixture_name
    rows = json.loads(path.read_text(encoding="utf-8"))
    count = 0
    for row in rows:
        body = row.get("body") or row.get("summary") or row["title"]
        fact = IntegrativeKnowledgeFact(
            fact_id=row["fact_id"],
            source_id=source_id,
            tier=tier,
            botanical_names=row.get("botanical_names") or [row.get("name", "")],
            ingredient=row.get("ingredient") or "",
            title=row["title"],
            body=body,
            provenance=_provenance(
                source_id=source_id,
                record_id=row["record_id"],
                url=row["url"],
                licence=scfg.licence,
                body=body,
                commercial_use=scfg.commercial_use,
                attribution=scfg.attribution,
            ),
            tags=list(row.get("tags") or []),
            payload=dict(row.get("payload") or {}),
        )
        store.upsert_fact(fact)
        count += 1
    return count


def parse_ema_statuses(cfg: IntegrativeKnowledgeConfig) -> List[EmaHerbalStatus]:
    if not cfg.is_operable("ema_hmpc"):
        return []
    scfg = cfg.sources["ema_hmpc"]
    path = _FIXTURE_ROOT / "ema" / "monographs.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    out: List[EmaHerbalStatus] = []
    for row in rows:
        body = row.get("summary") or row.get("body") or row["title"]
        monograph_id = row.get("monograph_id") or row.get("record_id") or row["fact_id"]
        prov = _provenance(
            source_id="ema_hmpc",
            record_id=monograph_id,
            url=row["url"],
            licence=scfg.licence,
            body=body,
            commercial_use=scfg.commercial_use,
            attribution=scfg.attribution,
        )
        out.append(
            EmaHerbalStatus(
                botanical_name=row.get("botanical_name") or row.get("name", ""),
                monograph_id=monograph_id,
                status=row["status"],
                summary=body,
                url=row["url"],
                provenance=prov,
            )
        )
    return out


def load_all_fixture_slices(
    store: IntegrativeKnowledgeStore,
    cfg: IntegrativeKnowledgeConfig | None = None,
) -> int:
    """Idempotent load of all permitted synthetic slices."""
    cfg = cfg or load_integrative_knowledge_config()
    if store.count() > 0:
        return store.count()
    total = 0
    total += load_duke_fixture_slice(store, cfg)
    total += load_json_source(
        store, cfg, source_id="coconut", fixture_name="coconut/compounds.json", tier=SourceTier.T4
    )
    total += load_json_source(
        store, cfg, source_id="lotus_wikidata", fixture_name="lotus/occurrences.json", tier=SourceTier.T4
    )
    total += load_json_source(
        store, cfg, source_id="nih_ods_factsheets", fixture_name="ods/factsheets.json", tier=SourceTier.T2
    )
    total += load_json_source(
        store,
        cfg,
        source_id="nccih_herbs_at_a_glance",
        fixture_name="nccih/herbs.json",
        tier=SourceTier.T2,
    )
    total += load_json_source(
        store, cfg, source_id="ema_hmpc", fixture_name="ema/monographs.json", tier=SourceTier.T1
    )
    total += load_json_source(
        store, cfg, source_id="europe_pmc", fixture_name="europe_pmc/articles.json", tier=SourceTier.T3
    )
    return total


def imppat_rows_if_cleared(cfg: IntegrativeKnowledgeConfig) -> Iterable[dict]:
    if not cfg.is_operable("imppat"):
        return ()
    path = _FIXTURE_ROOT / "imppat" / "plants.json"
    return json.loads(path.read_text(encoding="utf-8"))
