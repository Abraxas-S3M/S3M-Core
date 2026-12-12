#!/usr/bin/env python3
"""Generate MEDX model cards from manifests and admission evidence (MX-45)."""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from src.medical.model_version_lock import build_locked_version

_REPO = Path(__file__).resolve().parents[2]
_MANIFEST_DIR = _REPO / "configs" / "model_manifests"
_OUT_DIR = _REPO / "docs" / "medical" / "model_cards"


def _card_markdown(manifest_path: Path) -> str:
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    lock = build_locked_version(manifest_path, approver="model_cards_generator", repo_root=_REPO)
    model_id = str(manifest.get("model_id") or manifest_path.stem)
    display = str(manifest.get("display_name") or model_id)
    admission = manifest.get("admission") if isinstance(manifest.get("admission"), dict) else {}
    security = manifest.get("security") if isinstance(manifest.get("security"), dict) else {}
    lines = [
        f"# Model card — {display}",
        "",
        "> DRAFT — clinician review required",
        "",
        "## Model identity",
        f"- **Model ID:** `{model_id}`",
        f"- **Locked version:** `{lock.version_id}`",
        f"- **Manifest hash:** `{lock.manifest_hash}`",
        f"- **Source revision:** `{lock.revision}`",
        f"- **Weights SHA-256:** `{lock.weights_sha256 or 'PENDING_OPERATOR_VERIFICATION'}`",
        f"- **License:** `{lock.license or 'unspecified'}`",
        "",
        "## Intended use",
        f"- {str(manifest.get('purpose') or 'See intended-use registry — synthetic engineering only.')}",
        "",
        "## Training data (vendor-published)",
        "- _Placeholder: cite vendor model card / datasheet when weights are admitted._",
        "",
        "## Limitations",
        f"- Execution enabled in manifest: `{manifest.get('execution_enabled', False)}`",
        f"- Security execution flag: `{security.get('allow_model_execution', 'unspecified')}`",
        "",
        "## Evaluation (subgroup slots)",
        "| Subgroup | Metric | Result |",
        "| --- | --- | --- |",
        "| age_band | clinical_safety_review | _PENDING_EVAL_ |",
        "| sex | calibration | _PENDING_EVAL_ |",
        "| language | comprehension | _PENDING_EVAL_ |",
        "",
        "## Known failure modes",
        "- _Placeholder: document abstention/citation failure patterns from monitoring once inference is rehearsed._",
        "",
        "## Admission evidence",
        f"- Admission status: `{admission.get('status', 'unknown')}`",
        f"- Scanner passed: `{admission.get('scanner_passed', False)}`",
        f"- Evals passed: `{admission.get('evals_passed', False)}`",
        f"- Cosign verified at lock: `{lock.cosign_verified}`",
        "",
        "## Licence",
        f"- `{lock.license or 'unspecified'}`",
        "",
    ]
    return "\n".join(lines) + "\n"


def generate_all(*, out_dir: Path | None = None) -> list[Path]:
    target = out_dir or _OUT_DIR
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for manifest_path in sorted(_MANIFEST_DIR.glob("*.yaml")):
        if manifest_path.name == "aliases.yaml":
            continue
        model_id = manifest_path.stem
        out_path = target / f"{model_id}.md"
        out_path.write_text(_card_markdown(manifest_path), encoding="utf-8")
        written.append(out_path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate docs/medical/model_cards/*.md from manifests.")
    parser.add_argument("--out-dir", type=Path, default=_OUT_DIR)
    args = parser.parse_args(argv)
    paths = generate_all(out_dir=args.out_dir)
    print(f"Wrote {len(paths)} model cards to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())