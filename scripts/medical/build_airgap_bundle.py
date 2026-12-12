#!/usr/bin/env python3
"""Build MEDX air-gapped transfer manifest — checksums only; no downloads in tests."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.deployment.profile import list_bundled_profile_ids, validate_all_bundled_profiles  # noqa: E402

_DEFAULT_LOCK = _REPO / "requirements-medx.lock"
_DEFAULT_DOCKERFILE = _REPO / "docker" / "medx" / "Dockerfile"
_MODEL_MANIFEST = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(
    *,
    output_dir: Path,
    profile_id: str,
    lock_path: Path = _DEFAULT_LOCK,
    dockerfile_path: Path = _DEFAULT_DOCKERFILE,
    download: bool = False,
) -> dict[str, object]:
    if download:
        raise RuntimeError("air-gap bundle builder does not download artifacts in CI or tests")

    validation = validate_all_bundled_profiles()
    if validation.errors:
        raise RuntimeError("; ".join(validation.errors))

    artifacts: list[dict[str, str]] = []
    for path in (lock_path, dockerfile_path, _MODEL_MANIFEST):
        if path.is_file():
            artifacts.append(
                {
                    "path": str(path.relative_to(_REPO)),
                    "sha256": _sha256_file(path),
                }
            )

    wheel_lines: list[str] = []
    if lock_path.is_file():
        pkg_line = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*==[^\\]+)")
        for raw in lock_path.read_text(encoding="utf-8").splitlines():
            token = raw.strip().rstrip("\\").strip()
            if not token or token.startswith("#"):
                continue
            match = pkg_line.match(token)
            if match:
                wheel_lines.append(match.group(1).strip())

    bundle = {
        "schema": "medx.airgap_bundle.v1",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "deployment_profile": profile_id,
        "images": [
            {
                "name": "medx-api",
                "dockerfile": str(dockerfile_path.relative_to(_REPO)),
                "note": "Promote with digest-pinned tags recorded by operator registry",
            }
        ],
        "python_requirements": wheel_lines,
        "artifacts": artifacts,
        "model_manifest": str(_MODEL_MANIFEST.relative_to(_REPO)),
        "verify_command": (
            "python3 scripts/medical/build_airgap_bundle.py verify "
            f"--bundle-dir {output_dir.name}"
        ),
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checksums_path = output_dir / "SHA256SUMS"
    lines = [f"{item['sha256']}  {item['path']}" for item in artifacts]
    lines.append(f"{_sha256_file(manifest_path)}  manifest.json")
    checksums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    bundle["manifest_path"] = str(manifest_path)
    bundle["checksums_path"] = str(checksums_path)
    return bundle


def verify_bundle(bundle_dir: Path) -> dict[str, object]:
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts") or []
    mismatches: list[str] = []
    for item in artifacts:
        rel = str(item.get("path") or "")
        expected = str(item.get("sha256") or "")
        path = _REPO / rel
        if not path.is_file():
            mismatches.append(f"missing: {rel}")
            continue
        actual = _sha256_file(path)
        if actual != expected:
            mismatches.append(f"checksum mismatch: {rel}")
    return {"ok": not mismatches, "mismatches": mismatches}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    build_p = sub.add_parser("build", help="Write manifest + SHA256SUMS")
    build_p.add_argument("--output", type=Path, default=_REPO / "dist" / "medx-airgap")
    build_p.add_argument("--profile", default="onprem_airgapped")
    build_p.add_argument("--lock", type=Path, default=_DEFAULT_LOCK)

    verify_p = sub.add_parser("verify", help="Verify checksums against workspace")
    verify_p.add_argument("--bundle-dir", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "build":
        if args.profile not in list_bundled_profile_ids():
            print(f"unknown profile: {args.profile}", file=sys.stderr)
            return 2
        body = build_manifest(output_dir=args.output, profile_id=args.profile, lock_path=args.lock)
        print(json.dumps(body, indent=2, sort_keys=True))
        return 0
    body = verify_bundle(args.bundle_dir)
    print(json.dumps(body, indent=2, sort_keys=True))
    return 0 if body.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
