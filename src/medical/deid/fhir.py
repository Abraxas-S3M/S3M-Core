"""FHIR Bundle de-identification via FHIR-Tools-for-Anonymization (Safe Harbor) when available."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Mapping, MutableMapping, Optional

from src.medical.deid.config import FHIR_SAFE_HARBOR_PATH, sha256_file

_TOOL_NAME = "microsoft.fhir.anonymizer"


def _safe_harbor_config() -> Dict[str, Any]:
    if not FHIR_SAFE_HARBOR_PATH.is_file():
        raise FileNotFoundError(f"Missing Safe Harbor config: {FHIR_SAFE_HARBOR_PATH}")
    return json.loads(FHIR_SAFE_HARBOR_PATH.read_text(encoding="utf-8"))


def _redact_path(resource: MutableMapping[str, Any], dotted: str) -> None:
    parts = dotted.split(".")
    node: Any = resource
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            return
        node = node[part]
    if isinstance(node, dict):
        node.pop(parts[-1], None)


def _python_safe_harbor(bundle: Mapping[str, Any], rules: Mapping[str, Any]) -> Dict[str, Any]:
    """In-repo Safe Harbor fallback when the external CLI/container is not installed (tests/CI)."""
    out = json.loads(json.dumps(bundle))
    for entry in out.get("entry") or []:
        resource = entry.get("resource")
        if not isinstance(resource, dict):
            continue
        for rule in rules.get("processingRules") or []:
            if not isinstance(rule, dict):
                continue
            if rule.get("method") != "redact":
                continue
            path = str(rule.get("path") or "")
            if path.startswith("Bundle.") or not path:
                continue
            resource_type = resource.get("resourceType", "")
            if path.startswith(f"{resource_type}."):
                _redact_path(resource, path[len(resource_type) + 1 :])
    return out


def _run_cli(bundle: Mapping[str, Any], config_path: Path) -> Optional[Dict[str, Any]]:
    cmd = (os.environ.get("MEDX_FHIR_DEID_CMD") or "").strip()
    if not cmd:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        in_path = tmp_dir / "input.json"
        out_path = tmp_dir / "output.json"
        in_path.write_text(json.dumps(bundle), encoding="utf-8")
        argv = cmd.split() + [str(in_path), str(out_path), "--config", str(config_path)]
        proc = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0 or not out_path.is_file():
            raise RuntimeError(
                f"FHIR anonymizer failed (exit {proc.returncode}): {proc.stderr.strip()[:500]}"
            )
        return json.loads(out_path.read_text(encoding="utf-8"))


def anonymize_fhir_bundle(bundle: Mapping[str, Any]) -> Dict[str, Any]:
    rules = _safe_harbor_config()
    cli_result = _run_cli(bundle, FHIR_SAFE_HARBOR_PATH)
    if cli_result is not None:
        return cli_result
    return _python_safe_harbor(bundle, rules)


def fhir_tool_versions() -> Dict[str, str]:
    return {
        _TOOL_NAME: (os.environ.get("MEDX_FHIR_DEID_CMD") or "python_safe_harbor_fallback"),
        "config": FHIR_SAFE_HARBOR_PATH.name,
    }


def fhir_config_sha256() -> str:
    return sha256_file(FHIR_SAFE_HARBOR_PATH)


def bundle_sha256(bundle: Mapping[str, Any]) -> str:
    canonical = json.dumps(bundle, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
