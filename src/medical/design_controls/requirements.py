"""Requirements registry load, draft, and validation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from src.medical.design_controls.intended_use import load_intended_use, list_intended_use_modules
from src.medical.design_controls.paths import requirements_dir, repo_root
from src.medical.design_controls.pytest_nodes import collect_pytest_node_ids, medical_test_files_for_module

_REQ_REQUIRED = {"id", "statement", "source", "verification"}


def mod_token(module: str) -> str:
    return module.upper().replace("-", "_")


def safety_class_id(module: str) -> str:
    return f"SC-{mod_token(module)}"


def draft_requirements_for_module(
    module: str,
    *,
    test_node_ids: list[str],
    hazard_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Draft requirement entries from intended-use fields (status remains draft)."""
    iu = load_intended_use(module)
    token = mod_token(module)
    hazards = hazard_ids or []
    nodes = list(test_node_ids) or [
        "tests/medical/test_intended_use_files.py::test_intended_use_documents_match_schema"
    ]
    primary = nodes[0]

    requirements: list[dict[str, Any]] = []
    seq = 1

    def add(statement: str, source: str, *, verification: list[str] | None = None) -> None:
        nonlocal seq
        rid = f"REQ-{token}-{seq:03d}"
        seq += 1
        requirements.append(
            {
                "id": rid,
                "statement": statement.strip(),
                "source": source,
                "safety_class_link": safety_class_id(module),
                "hazard_ids": list(hazards),
                "verification": verification or [primary],
                "status": "draft",
            }
        )

    purpose = str(iu.get("purpose", "")).strip()
    if purpose:
        add(purpose, "intended_use", verification=nodes[: min(3, len(nodes))] or [primary])

    for prohibited in iu.get("prohibited_actions") or []:
        if isinstance(prohibited, str) and prohibited.strip():
            add(f"SHALL NOT: {prohibited.strip()}", "intended_use")

    for output in iu.get("outputs") or []:
        if isinstance(output, str) and output.strip():
            add(f"Output control: {output.strip()}", "intended_use")

    device_rationale = str(iu.get("device_rationale", "")).strip()
    if device_rationale:
        add(f"Device rationale recorded: {device_rationale}", "intended_use")

    add(
        "IEC 62304 software unit verification shall include automated tests for this module.",
        "regulation",
        verification=nodes,
    )

    return {
        "module": module,
        "status": "draft",
        "requirements": requirements,
    }


def discover_test_node_ids_for_module(module: str, known_nodes: set[str]) -> list[str]:
    """Match pytest nodes whose file path mentions the module slug."""
    slug = module.lower()
    slug_alt = slug.replace("_", "")
    patterns = [
        re.compile(rf"tests/medical/(?:[^/]+/)*[^:]*{re.escape(slug)}[^:]*\.py::"),
        re.compile(rf"tests/medical/[^:]*{re.escape(slug)}[^:]*\.py::"),
    ]
    matched: list[str] = []
    for node in sorted(known_nodes):
        for pat in patterns:
            if pat.search(node):
                matched.append(node)
                break
    if not matched and slug_alt != slug:
        for node in sorted(known_nodes):
            if slug_alt in node.lower().replace("_", ""):
                matched.append(node)
    if not matched:
        for node in sorted(known_nodes):
            if f"/{slug}/" in node or f"test_{slug}" in node:
                matched.append(node)
    if not matched:
        matched = ["tests/medical/test_intended_use_files.py::test_intended_use_documents_match_schema"]
    return matched


def write_requirements_document(module: str, doc: dict[str, Any], *, out_dir: Path | None = None) -> Path:
    target_dir = out_dir or requirements_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{module}.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def load_requirements_document(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} must be a mapping")
    return raw


def load_all_requirements(*, req_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    directory = req_dir or requirements_dir()
    docs: dict[str, dict[str, Any]] = {}
    if not directory.is_dir():
        return docs
    for path in sorted(directory.glob("*.yaml")):
        docs[path.stem] = load_requirements_document(path)
    return docs


def validate_requirements_document(doc: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    module = doc.get("module")
    if not isinstance(module, str) or not module:
        errors.append("module must be a non-empty string")
    reqs = doc.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        errors.append("requirements must be a non-empty list")
        return errors
    seen: set[str] = set()
    for idx, req in enumerate(reqs):
        if not isinstance(req, dict):
            errors.append(f"requirements[{idx}] must be a mapping")
            continue
        missing = _REQ_REQUIRED - set(req.keys())
        if missing:
            errors.append(f"{req.get('id', idx)}: missing {sorted(missing)}")
        rid = str(req.get("id", ""))
        if rid in seen:
            errors.append(f"duplicate requirement id: {rid}")
        seen.add(rid)
        ver = req.get("verification")
        if not isinstance(ver, list) or not ver:
            errors.append(f"{rid}: verification must be a non-empty list")
    return errors


def modules_missing_requirements_files() -> list[str]:
    expected = set(list_intended_use_modules())
    existing = {p.stem for p in requirements_dir().glob("*.yaml")} if requirements_dir().is_dir() else set()
    return sorted(expected - existing)


def collect_module_test_nodes(module: str, *, known_nodes: set[str] | None = None) -> list[str]:
    """Prefer module-scoped pytest collection; fall back to name matching a known pool."""
    files = medical_test_files_for_module(module)
    collected: set[str] = set()
    if files:
        for path in files:
            try:
                collected |= collect_pytest_node_ids(test_paths=[path], markers=None)
            except RuntimeError:
                continue
    if collected:
        return sorted(collected)
    pool = known_nodes or set()
    if pool:
        return discover_test_node_ids_for_module(module, pool)
    return discover_test_node_ids_for_module(module, set())


def draft_all_requirements(*, known_nodes: set[str] | None = None) -> dict[str, dict[str, Any]]:
    drafted: dict[str, dict[str, Any]] = {}
    for module in list_intended_use_modules():
        nodes = collect_module_test_nodes(module, known_nodes=known_nodes)
        drafted[module] = draft_requirements_for_module(module, test_node_ids=nodes)
    return drafted


def git_repo_root() -> Path:
    return repo_root()
