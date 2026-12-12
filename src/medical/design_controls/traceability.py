"""Traceability validation and report rendering."""

from __future__ import annotations

import html
from typing import Any

from src.medical.design_controls.hazards import hazard_index, load_hazards, validate_hazards_document
from src.medical.design_controls.paths import repo_root
from src.medical.design_controls.pytest_nodes import _normalize_node_id, collect_pytest_node_ids, node_exists
from src.medical.design_controls.requirements import (
    load_all_requirements,
    validate_requirements_document,
)
from src.medical.design_controls.safety import load_safety_classes, module_to_iec_class


def known_nodes_for_requirements(requirements: dict[str, dict[str, Any]]) -> set[str]:
    """Collect pytest nodes only for files referenced by the registry (faster, fewer imports)."""
    root = repo_root()
    files: set[str] = set()
    for doc in requirements.values():
        for req in doc.get("requirements") or []:
            if not isinstance(req, dict):
                continue
            for node in req.get("verification") or []:
                if isinstance(node, str) and "::" in node:
                    files.add(node.split("::", 1)[0])
    known: set[str] = set()
    for rel in sorted(files):
        path = root / rel
        if not path.is_file():
            continue
        try:
            known |= collect_pytest_node_ids(test_paths=[path], markers=None)
        except RuntimeError:
            continue
    return known


def validate_traceability(
    *,
    requirements: dict[str, dict[str, Any]] | None = None,
    hazards_doc: dict[str, Any] | None = None,
    safety_doc: dict[str, Any] | None = None,
    known_nodes: set[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    reqs = requirements or load_all_requirements()
    hazards_doc = hazards_doc if hazards_doc is not None else load_hazards()
    safety_doc = safety_doc if safety_doc is not None else load_safety_classes()
    iec_by_module = module_to_iec_class(safety_doc)

    errors.extend(validate_hazards_document(hazards_doc))

    if known_nodes is None:
        known_nodes = known_nodes_for_requirements(reqs)

    req_ids: set[str] = set()
    for module, doc in reqs.items():
        errors.extend(validate_requirements_document(doc))
        if doc.get("module") != module:
            errors.append(f"{module}.yaml: module field mismatch ({doc.get('module')!r})")
        for req in doc.get("requirements") or []:
            if not isinstance(req, dict):
                continue
            rid = str(req.get("id", ""))
            req_ids.add(rid)
            verification = req.get("verification") or []
            if not verification:
                errors.append(f"{rid}: no verification")
                continue
            for node in verification:
                if not isinstance(node, str):
                    errors.append(f"{rid}: invalid verification entry {node!r}")
                    continue
                if known_nodes is not None:
                    if not node_exists(node, known_nodes):
                        errors.append(f"{rid}: unknown pytest node {node}")
                elif not node_exists(node):
                    errors.append(f"{rid}: unknown pytest node {node}")

            iec = iec_by_module.get(module, "A")
            if iec in {"B", "C"} and not verification:
                errors.append(f"{rid}: class {iec} module requirement lacks verification")

    for hid, hazard in hazard_index(hazards_doc).items():
        controls = hazard.get("risk_controls") or []
        if not controls:
            errors.append(f"{hid}: no risk_controls")
            continue
        for rid in controls:
            if str(rid) not in req_ids:
                errors.append(f"{hid}: risk_control {rid} not found in requirements registry")

    return errors


def render_traceability_markdown(
    *,
    requirements: dict[str, dict[str, Any]] | None = None,
    hazards_doc: dict[str, Any] | None = None,
    validation_errors: list[str] | None = None,
) -> str:
    reqs = requirements or load_all_requirements()
    hazards_doc = hazards_doc if hazards_doc is not None else load_hazards()
    lines = [
        "# MEDX design-control traceability (IEC 62304)",
        "",
        "DRAFT — clinical and quality review required.",
        "",
    ]
    if validation_errors:
        lines.append("## Validation status: FAILED")
        lines.append("")
        for err in validation_errors:
            lines.append(f"- {err}")
        lines.append("")

    lines.append("## Requirements → verification")
    lines.append("")
    for module in sorted(reqs.keys()):
        doc = reqs[module]
        lines.append(f"### {module}")
        lines.append("")
        for req in doc.get("requirements") or []:
            rid = req.get("id")
            lines.append(f"- **{rid}** — {req.get('statement')}")
            lines.append(f"  - source: {req.get('source')}")
            lines.append(f"  - hazards: {', '.join(req.get('hazard_ids') or []) or '—'}")
            for node in req.get("verification") or []:
                lines.append(f"  - verifies: `{node}`")
        lines.append("")

    lines.append("## Hazards → controls")
    lines.append("")
    for h in hazards_doc.get("hazards") or []:
        lines.append(f"- **{h.get('id')}** — {h.get('hazard')} (S{h.get('severity')}/P{h.get('probability')})")
        lines.append(f"  - controls: {', '.join(h.get('risk_controls') or [])}")
    lines.append("")
    return "\n".join(lines)


def render_traceability_html(markdown_body: str) -> str:
    esc = html.escape(markdown_body)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>MEDX traceability</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem; line-height: 1.45; }}
    pre {{ white-space: pre-wrap; background: #f6f8fa; padding: 1rem; border-radius: 6px; }}
  </style>
</head>
<body>
  <pre>{esc}</pre>
</body>
</html>
"""


def requirements_touched_by_paths(paths: list[str]) -> list[str]:
    """List requirement ids whose verification references a touched test path."""
    touched: set[str] = set()
    normalized_paths = {p.replace("\\", "/") for p in paths}
    for _module, doc in load_all_requirements().items():
        for req in doc.get("requirements") or []:
            rid = str(req.get("id", ""))
            for node in req.get("verification") or []:
                file_part = _normalize_node_id(str(node)).split("::", 1)[0]
                for changed in normalized_paths:
                    if file_part == changed or file_part.endswith(changed) or changed.endswith(file_part):
                        touched.add(rid)
    return sorted(touched)
