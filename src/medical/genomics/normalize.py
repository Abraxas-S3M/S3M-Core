"""HGVS validation/normalization and GA4GH VRS identifiers for the living genome (MX-18).

Live SeqRepo/UTA-backed VRS computation is operator-hosted; unit tests and CI rely on recorded
fixtures so no container services are required in the public repository.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
import os
from typing import Any, Dict, Optional, Protocol, Tuple

_RECORDED_FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "fixtures"
    / "medical"
    / "genomics"
    / "recorded_vrs_normalization_v1.json"
)

_HGVS_TRANSCRIPT_C_PATTERN = re.compile(
    r"^\s*(?P<transcript>NM_\d+\.\d+)\s*:\s*(?P<change>c\..+)\s*$",
    re.IGNORECASE,
)


class GenomeBuild(str, Enum):
    """Reference assembly for variant normalization — tactical genomics audits require explicit build."""

    GRCH37 = "GRCh37"
    GRCH38 = "GRCh38"


@dataclass(frozen=True)
class LiftoverProvenance:
    """Documents assembly lift when incoming HGVS used a different build than the canonical store."""

    source_build: GenomeBuild
    target_build: GenomeBuild
    method: str
    chain_file: str
    lifted_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_build": self.source_build.value,
            "target_build": self.target_build.value,
            "method": self.method,
            "chain_file": self.chain_file,
            "lifted_at": self.lifted_at,
        }


@dataclass(frozen=True)
class NormalizedVariantIdentity:
    """Stable variant identity: canonical HGVS plus VRS digest for evidence history joins."""

    source_hgvs: str
    canonical_hgvs: str
    vrs_id: str
    transcript_id: str
    genome_build: GenomeBuild
    normalize_backend: str
    liftover: Optional[LiftoverProvenance] = None
    vep_consequence: Optional[Dict[str, Any]] = None
    draft_label: str = "DRAFT — clinician review required"

    def storage_key(self) -> str:
        return self.vrs_id


class VariantNormalizer(Protocol):
    def normalize(
        self,
        hgvs_expression: str,
        *,
        genome_build: GenomeBuild = GenomeBuild.GRCH38,
        transcript_id: Optional[str] = None,
        liftover: Optional[LiftoverProvenance] = None,
    ) -> NormalizedVariantIdentity:
        ...


def _collapse_hgvs_whitespace(raw: str) -> str:
    return re.sub(r"\s+", "", raw.strip())


def _uppercase_hgvs_c_allele_tokens(change_body: str) -> str:
    """Normalize common c. allele tokens so equivalent strings collide before VRS assignment."""

    def _upper_letters(fragment: str) -> str:
        return "".join(ch.upper() if ch.isalpha() else ch for ch in fragment)

    if ">" in change_body:
        left, right = change_body.split(">", 1)
        return f"{_upper_letters(left)}>{_upper_letters(right)}"
    return _upper_letters(change_body)


def _canonicalize_transcript_c_hgvs(raw: str) -> Tuple[Optional[str], Optional[str], str]:
    """Lightweight HGVS c. normalization when biocommons hgvs is not installed (fail closed on parse errors)."""
    collapsed = _collapse_hgvs_whitespace(raw)
    match = _HGVS_TRANSCRIPT_C_PATTERN.match(collapsed)
    if not match:
        return None, None, "hgvs_parse_failed"
    transcript = match.group("transcript").upper()
    change = match.group("change")
    if not change.startswith("c."):
        return None, None, "hgvs_parse_failed"
    change_body = change[2:]
    change_body = change_body.replace(" ", "")
    change_body = _uppercase_hgvs_c_allele_tokens(change_body)
    canonical = f"{transcript}:c.{change_body}"
    return canonical, transcript, "builtin_transcript_c"


def _try_biocommons_canonical(raw: str) -> Tuple[Optional[str], Optional[str], str]:
    try:
        from hgvs import parser  # type: ignore[import-untyped]
        from hgvs.normalizer import Normalizer  # type: ignore[import-untyped]
    except ImportError:
        return _canonicalize_transcript_c_hgvs(raw)

    try:
        p = parser.Parser()
        norm = Normalizer()
        variant = p.parse_hgvs_variant(raw)
        normalized = norm.normalize(variant)
        transcript = str(getattr(normalized, "acct", "")) or str(variant.acct)
        seq = normalized.posedit or variant.posedit
        hgvs_text = f"{transcript}:{seq}"
        return hgvs_text, transcript, "biocommons_hgvs"
    except Exception:
        return None, None, "hgvs_normalize_rejected"


@lru_cache(maxsize=2)
def _load_recorded_index(fixture_path: str) -> Dict[str, Dict[str, Any]]:
    path = Path(fixture_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    index: Dict[str, Dict[str, Any]] = {}
    for entry in data.get("entries") or []:
        canonical = str(entry["canonical_hgvs"])
        for raw in entry.get("inputs") or [canonical]:
            key = _collapse_hgvs_whitespace(str(raw)).upper()
            index[key] = entry
        index[_collapse_hgvs_whitespace(canonical).upper()] = entry
    return index


def _recorded_vrs_for_canonical(
    canonical_hgvs: str,
    *,
    genome_build: GenomeBuild,
    fixture_path: Path,
) -> Tuple[str, str, str]:
    canonical_hgvs = _collapse_hgvs_whitespace(canonical_hgvs)
    if ":" in canonical_hgvs:
        tx, change = canonical_hgvs.split(":", 1)
        if change.lower().startswith("c."):
            canonical_hgvs = f"{tx.upper()}:{change[:2]}{_uppercase_hgvs_c_allele_tokens(change[2:])}"
    idx = _load_recorded_index(str(fixture_path))
    lookup = _collapse_hgvs_whitespace(canonical_hgvs).upper()
    entry = idx.get(lookup)
    if entry:
        return (
            str(entry["vrs_id"]),
            str(entry["transcript_id"]),
            str(entry.get("hgvs_normalize_source") or "recorded_fixture"),
        )
    # Deterministic synthetic VRS for unlisted fixtures — still stable per canonical HGVS.
    digest = hashlib.sha256(f"{genome_build.value}|{canonical_hgvs}".encode("utf-8")).hexdigest()[:16]
    transcript = canonical_hgvs.split(":", 1)[0]
    return f"ga4gh:VA.synthetic.{digest}", transcript, "deterministic_fallback"


def _try_vep_consequence(canonical_hgvs: str, *, genome_build: GenomeBuild) -> Optional[Dict[str, Any]]:
    """Optional Ensembl VEP annotation via knowledge connectors when ``MEDX_VEP_KNOWLEDGE=1``."""
    if os.environ.get("MEDX_VEP_KNOWLEDGE") != "1":
        return None
    try:
        from src.medical.knowledge.service import get_knowledge_service

        svc = get_knowledge_service()
        query = f"build:{genome_build.value}|variant:{canonical_hgvs}"
        out = svc.search("ensembl_vep", query)
        rows = out.get("results") or []
        if not rows:
            return None
        payload = rows[0].get("payload") if isinstance(rows[0], dict) else {}
        if not isinstance(payload, dict):
            return None
        return {
            "source_id": "ensembl_vep",
            "genome_build": genome_build.value,
            "consequences": payload.get("consequences"),
            "licence": out.get("licence"),
            "draft_notice": "DRAFT — clinician review required",
        }
    except Exception:
        return None


def _try_live_vrs(canonical_hgvs: str, *, genome_build: GenomeBuild) -> Optional[str]:
    """Optional GA4GH vrs-python path when operator containers (SeqRepo/UTA) are configured."""
    try:
        import os

        if os.environ.get("MEDX_VRS_LIVE") != "1":
            return None
        from ga4gh.vrs.dataproxy import SeqRepoRESTDataProxy  # type: ignore[import-untyped]
        from ga4gh.vrs.extras.translator import Translator  # type: ignore[import-untyped]
    except ImportError:
        return None

    try:
        base = os.environ.get("MEDX_SEQREPO_REST_URL", "http://127.0.0.1:5001/seqrepo")
        uta = os.environ.get("MEDX_UTA_URL", "sqlite:////tmp/uta.sqlite")
        dp = SeqRepoRESTDataProxy(base_url=base)
        translator = Translator(data_proxy=dp, translate_sequence_identifiers=True, identify=True)
        variation = translator.translate_from(f"{canonical_hgvs}?namespace=refseq")
        if variation is None:
            return None
        from ga4gh.vrs import __version__  # type: ignore[import-untyped]

        del __version__, uta, genome_build
        return str(variation.as_digest())
    except Exception:
        return None


class HgvsVrsVariantNormalizer:
    """Parse and normalize HGVS, then attach a VRS identifier for longitudinal evidence tracking."""

    def __init__(self, *, recorded_fixture: Optional[Path] = None) -> None:
        self._fixture = recorded_fixture or _RECORDED_FIXTURE

    def normalize(
        self,
        hgvs_expression: str,
        *,
        genome_build: GenomeBuild = GenomeBuild.GRCH38,
        transcript_id: Optional[str] = None,
        liftover: Optional[LiftoverProvenance] = None,
    ) -> NormalizedVariantIdentity:
        raw = (hgvs_expression or "").strip()
        if not raw:
            raise ValueError("hgvs_expression is required")

        canonical, parsed_transcript, backend = _try_biocommons_canonical(raw)
        if canonical is None:
            raise ValueError(f"HGVS normalization failed ({backend})")

        if transcript_id and parsed_transcript and transcript_id.upper() != parsed_transcript.upper():
            raise ValueError("transcript_id conflicts with HGVS transcript accession")

        transcript = (transcript_id or parsed_transcript or "").strip()
        if not transcript:
            raise ValueError("transcript_id could not be resolved")

        live_vrs = _try_live_vrs(canonical, genome_build=genome_build)
        if live_vrs:
            vrs_id = live_vrs
            vrs_backend = "ga4gh_vrs_live"
        else:
            vrs_id, rec_transcript, vrs_backend = _recorded_vrs_for_canonical(
                canonical,
                genome_build=genome_build,
                fixture_path=self._fixture,
            )
            if not transcript:
                transcript = rec_transcript

        vep_block = _try_vep_consequence(canonical, genome_build=genome_build)
        normalize_backend = f"{backend}+{vrs_backend}"
        if vep_block:
            normalize_backend = f"{normalize_backend}+ensembl_vep_knowledge"

        return NormalizedVariantIdentity(
            source_hgvs=raw,
            canonical_hgvs=canonical,
            vrs_id=vrs_id,
            transcript_id=transcript,
            genome_build=genome_build,
            normalize_backend=normalize_backend,
            liftover=liftover,
            vep_consequence=vep_block,
        )


_default_normalizer = HgvsVrsVariantNormalizer()


def normalize_variant(
    hgvs_expression: str,
    *,
    genome_build: GenomeBuild = GenomeBuild.GRCH38,
    transcript_id: Optional[str] = None,
    liftover: Optional[LiftoverProvenance] = None,
    normalizer: Optional[VariantNormalizer] = None,
) -> NormalizedVariantIdentity:
    engine = normalizer or _default_normalizer
    return engine.normalize(
        hgvs_expression,
        genome_build=genome_build,
        transcript_id=transcript_id,
        liftover=liftover,
    )
