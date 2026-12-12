"""Versioned prompt templates with content hashes for change control."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import yaml

_DEFAULT_DIR = Path("configs/medical/prompt_templates")


@dataclass(frozen=True)
class PromptTemplateVersion:
    template_id: str
    version: str
    content_sha256: str
    path: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "template_id": self.template_id,
            "version": self.version,
            "content_sha256": self.content_sha256,
            "path": self.path,
        }


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_prompt_template_versions(
    template_id: str,
    *,
    templates_dir: Optional[Path] = None,
) -> List[PromptTemplateVersion]:
    base = templates_dir or _DEFAULT_DIR
    manifest = base / f"{template_id}.yaml"
    if not manifest.is_file():
        return []
    doc = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    versions_raw = doc.get("versions") if isinstance(doc, dict) else []
    out: List[PromptTemplateVersion] = []
    if not isinstance(versions_raw, list):
        return out
    for row in versions_raw:
        if not isinstance(row, dict):
            continue
        rel = str(row.get("path") or "")
        content_path = base / rel
        content = content_path.read_text(encoding="utf-8") if content_path.is_file() else ""
        out.append(
            PromptTemplateVersion(
                template_id=template_id,
                version=str(row.get("version") or ""),
                content_sha256=sha256_text(content),
                path=rel,
            )
        )
    return out


def active_prompt_hash(template_id: str, *, templates_dir: Optional[Path] = None) -> str:
    versions = load_prompt_template_versions(template_id, templates_dir=templates_dir)
    if not versions:
        return ""
    # Highest lexical version for engineering; production would use explicit active pin.
    chosen = sorted(versions, key=lambda v: v.version)[-1]
    return chosen.content_sha256
