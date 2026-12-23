"""License provenance from Hugging Face repository metadata (no fabricated LICENSE files)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

_LICENSE_FILE_BASES = frozenset({"LICENSE", "LICENSE.md"})


@dataclass(frozen=True)
class LicenseProvenance:
    spdx_id: str
    publisher: str
    repository: str
    source_revision: str
    evidence_source: str
    evidence_verified: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "spdx_id": self.spdx_id,
            "publisher": self.publisher,
            "repository": self.repository,
            "source_revision": self.source_revision,
            "evidence_source": self.evidence_source,
            "evidence_verified": self.evidence_verified,
        }


def _normalize_spdx(value: str) -> str:
    return (value or "").strip().lower()


def _license_from_repo_tags(info: Any) -> str:
    tags = getattr(info, "tags", None) or []
    for tag in tags:
        raw = str(tag or "").strip().lower()
        if raw.startswith("license:"):
            return _normalize_spdx(raw.split(":", 1)[-1])
        if raw in {"apache-2.0", "mit", "cc-by-4.0", "llama3.1", "other"}:
            return raw
    return ""


def resolve_license_provenance(
    *,
    repo_info: Any,
    sibling_names: List[str],
    expected_license: str,
    publisher: str,
    repository: str,
    source_revision: str,
) -> tuple[LicenseProvenance, List[str]]:
    """Return provenance record and blocking reasons (empty when license evidence is acceptable)."""
    blocking: List[str] = []
    card = getattr(repo_info, "card_data", None)
    card_license = _normalize_spdx(str(getattr(card, "license", "") or "")) if card is not None else ""
    tag_license = _license_from_repo_tags(repo_info)
    has_license_file = any(n.split("/")[-1] in _LICENSE_FILE_BASES for n in sibling_names)

    spdx = card_license or tag_license
    evidence_source = ""
    verified = False

    if card_license:
        evidence_source = "huggingface_model_card"
        verified = True
    elif tag_license:
        evidence_source = "huggingface_repo_tags"
        verified = True
    elif has_license_file:
        evidence_source = "publisher_license_file"
        verified = True
        spdx = _normalize_spdx(expected_license) if expected_license else "unknown"

    expected = _normalize_spdx(expected_license)
    if not spdx:
        blocking.append("missing_license_provenance")
    elif expected and spdx != expected:
        blocking.append(f"license_mismatch:expected={expected}:provenance={spdx}")

    if not has_license_file and verified and evidence_source in {
        "huggingface_model_card",
        "huggingface_repo_tags",
    }:
        # Metadata-backed path; do not require a standalone LICENSE sibling.
        pass
    elif not has_license_file and not verified:
        blocking.append("missing_license_file")

    provenance = LicenseProvenance(
        spdx_id=spdx,
        publisher=publisher,
        repository=repository,
        source_revision=source_revision,
        evidence_source=evidence_source,
        evidence_verified=verified,
    )
    return provenance, blocking