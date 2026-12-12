"""Data-store inventory — every MEDX SQLite path must be registered for compliance review."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

import yaml

_REPO = Path(__file__).resolve().parents[3]
_MEDICAL_SRC = _REPO / "src" / "medical"
_DEFAULT_INVENTORY = _REPO / "configs" / "medical" / "data_inventory.yaml"

_PATH_RE = re.compile(
    r"""["']((?:data/medical/[^"']+|data/medx[^"']*))["']""",
    re.MULTILINE,
)

# Classifications for discovered store modules (synthetic MEDX only).
_STORE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "access_lifecycle": {
        "data_classes": ["operational", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "audit_compliance_min",
    },
    "care_plans": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "case": {
        "data_classes": ["phi", "operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "cohort": {
        "data_classes": ["research", "phi"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "research_dataset",
    },
    "ddil_sync": {
        "data_classes": ["phi", "operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "fhir": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "fhir_intake": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "fhir_staging_checkpoint": {
        "data_classes": ["operational"],
        "tenant_column": None,
        "retention_rule_id": "cache_ttl",
    },
    "follow_up": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "integrative": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "knowledge_cache": {
        "data_classes": ["operational"],
        "tenant_column": None,
        "retention_rule_id": "cache_ttl",
    },
    "literature": {
        "data_classes": ["operational", "research"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "cache_ttl",
    },
    "med_rec": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "military": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "model_gateway_audit": {
        "data_classes": ["operational"],
        "tenant_column": None,
        "retention_rule_id": "audit_compliance_min",
    },
    "patient_inputs": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "patient_profile": {
        "data_classes": ["phi", "pii", "genomic"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "payer": {
        "data_classes": ["pii", "operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "persistence": {
        "data_classes": ["phi", "operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "pgx": {
        "data_classes": ["genomic", "phi"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "genomic_clinical",
    },
    "platform_audit": {
        "data_classes": ["operational"],
        "tenant_column": None,
        "retention_rule_id": "audit_compliance_min",
    },
    "platform_consent": {
        "data_classes": ["pii", "sud_part2"],
        "tenant_column": None,
        "retention_rule_id": "audit_compliance_min",
    },
    "precision": {
        "data_classes": ["genomic", "phi"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "genomic_clinical",
    },
    "disease_knowledge": {
        "data_classes": ["operational", "genomic"],
        "tenant_column": None,
        "retention_rule_id": "clinical_record_min",
    },
    "reminders": {
        "data_classes": ["pii", "operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "reports": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "research_lab": {
        "data_classes": ["research", "genomic"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "research_dataset",
    },
    "rpm": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "scheduling": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "smart_interop": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "telehealth": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "workflow": {
        "data_classes": ["phi", "operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "care_episode": {
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    "deid": {
        "data_classes": ["operational"],
        "tenant_column": None,
        "retention_rule_id": "cache_ttl",
    },
    "synthetic_case": {
        "data_classes": ["research", "phi"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "research_dataset",
    },
    "lifecycle": {
        "data_classes": ["operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "audit_compliance_min",
    },
}

# Additional path-only stores discovered by regex (not tied to one store.py id).
_EXTRA_PATH_ENTRIES: List[Dict[str, Any]] = [
    {
        "id": "care_episode_referral",
        "module": "src.medical.care_episode.referral.service",
        "path_pattern": "data/medical/medx_care_episode_referral.db",
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    {
        "id": "follow_up_export",
        "module": "src.medical.follow_up_export.service",
        "path_pattern": "data/medical/follow_up_summary_export.db",
        "data_classes": ["phi", "pii"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    {
        "id": "site_policy_release",
        "module": "src.medical.site_policy.service",
        "path_pattern": "data/medical/site_policy_release.db",
        "data_classes": ["operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "audit_compliance_min",
    },
    {
        "id": "workflow_change_brief",
        "module": "src.medical.workflow.change_brief_service",
        "path_pattern": "data/medical/medx_change_brief.db",
        "data_classes": ["operational"],
        "tenant_column": "tenant_id",
        "retention_rule_id": "clinical_record_min",
    },
    {
        "id": "open_food_facts",
        "module": "src.medical.knowledge.cache",
        "path_pattern": "data/medical/knowledge/open_food_facts_*",
        "data_classes": ["operational"],
        "tenant_column": None,
        "retention_rule_id": "never_persist_open_food_facts",
        "notes": "Open Food Facts lookups must not be stored at rest.",
    },
]


@dataclass(frozen=True)
class InventoryStoreEntry:
    id: str
    module: str
    path_pattern: str
    data_classes: Sequence[str]
    tenant_column: Optional[str]
    retention_rule_id: str
    env_override: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class InventoryDocument:
    version: int
    stores: List[InventoryStoreEntry] = field(default_factory=list)


def repo_root() -> Path:
    return _REPO


def _module_from_store_path(path: Path) -> str:
    rel = path.relative_to(_MEDICAL_SRC)
    parts = list(rel.parts[:-1]) if rel.name == "store.py" else list(rel.parts)
    if not parts:
        return "src.medical"
    return "src.medical." + ".".join(parts)


def _store_id_from_module(module: str) -> str:
    suffix = module.removeprefix("src.medical.")
    if suffix.endswith(".store"):
        suffix = suffix[: -len(".store")]
    return suffix.replace(".", "_").split("_store")[0]


def _path_from_store_module(store_py: Path) -> Optional[str]:
    text = store_py.read_text(encoding="utf-8")
    matches = _PATH_RE.findall(text)
    if matches:
        return sorted(set(matches))[0]
    if "data/medical" in text:
        for line in text.splitlines():
            if "data/medical" in line and "join" in line:
                return "data/medical/" + store_py.parent.name + "/store.db"
    parent = store_py.parent.name
    if parent in _STORE_DEFAULTS:
        return f"data/medical/{parent}/store.db"
    return None


def discover_medx_stores(*, medical_src: Path | None = None) -> List[Dict[str, Any]]:
    """Scan MEDX source for SQLite store modules and default path patterns."""
    root = medical_src or _MEDICAL_SRC
    discovered: Dict[str, Dict[str, Any]] = {}

    for store_py in sorted(root.rglob("store.py")):
        module = _module_from_store_path(store_py)
        store_id = _store_id_from_module(module)
        if store_id == "terminology":
            store_id = "fhir_intake"
        path_pattern = _path_from_store_module(store_py)
        defaults = _STORE_DEFAULTS.get(store_id.replace("_store", ""), _STORE_DEFAULTS.get(store_id))
        if path_pattern is None and defaults is None:
            continue
        entry: Dict[str, Any] = {
            "id": store_id,
            "module": module,
            "path_pattern": path_pattern or f"data/medical/{store_id}/store.db",
            "data_classes": list((defaults or {}).get("data_classes", ["operational"])),
            "tenant_column": (defaults or {}).get("tenant_column"),
            "retention_rule_id": (defaults or {}).get("retention_rule_id", "clinical_record_min"),
        }
        discovered[entry["id"]] = entry

    # Platform stores (not always named store.py).
    discovered.setdefault(
        "platform_audit",
        {
            "id": "platform_audit",
            "module": "src.medical.platform_hooks",
            "path_pattern": "data/medical/platform/audit_chain.db",
            "data_classes": ["operational"],
            "tenant_column": None,
            "retention_rule_id": "audit_compliance_min",
        },
    )
    discovered.setdefault(
        "platform_consent",
        {
            "id": "platform_consent",
            "module": "src.medical.platform_hooks",
            "path_pattern": "data/medical/platform/consent.db",
            "data_classes": ["pii", "sud_part2"],
            "tenant_column": None,
            "retention_rule_id": "audit_compliance_min",
        },
    )
    discovered.setdefault(
        "patient_profile",
        {
            "id": "patient_profile",
            "module": "src.medical.pet.store",
            "path_pattern": "data/medx_patient_profile.db",
            "data_classes": ["phi", "pii", "genomic"],
            "tenant_column": "tenant_id",
            "retention_rule_id": "clinical_record_min",
            "env_override": "S3M_MEDX_PROFILE_DB",
        },
    )
    discovered.setdefault(
        "persistence",
        {
            "id": "persistence",
            "module": "src.medical.persistence.store",
            "path_pattern": "data/medx_workflow.db",
            "data_classes": ["phi", "operational"],
            "tenant_column": "tenant_id",
            "retention_rule_id": "clinical_record_min",
            "env_override": "MEDX_DB_PATH",
        },
    )
    discovered.setdefault(
        "knowledge_cache",
        {
            "id": "knowledge_cache",
            "module": "src.medical.knowledge.cache",
            "path_pattern": "data/medical/knowledge/cache.db",
            "data_classes": ["operational"],
            "tenant_column": None,
            "retention_rule_id": "cache_ttl",
        },
    )

    for extra in _EXTRA_PATH_ENTRIES:
        discovered[extra["id"]] = dict(extra)

    return sorted(discovered.values(), key=lambda x: x["id"])


def load_data_inventory(path: Path | None = None) -> InventoryDocument:
    inventory_path = path or _DEFAULT_INVENTORY
    raw = yaml.safe_load(inventory_path.read_text(encoding="utf-8"))
    stores = [
        InventoryStoreEntry(
            id=str(item["id"]),
            module=str(item["module"]),
            path_pattern=str(item["path_pattern"]),
            data_classes=list(item.get("data_classes") or []),
            tenant_column=item.get("tenant_column"),
            retention_rule_id=str(item["retention_rule_id"]),
            env_override=item.get("env_override"),
            notes=item.get("notes"),
        )
        for item in raw.get("stores") or []
    ]
    return InventoryDocument(version=int(raw.get("version", 1)), stores=stores)


def validate_inventory_complete(
    inventory: InventoryDocument | None = None,
    *,
    discovered: Sequence[Mapping[str, Any]] | None = None,
) -> List[str]:
    """Return human-readable gaps when code exposes stores missing from inventory."""
    inv = inventory or load_data_inventory()
    disc = list(discovered or discover_medx_stores())
    inv_ids: Set[str] = {s.id for s in inv.stores}
    errors: List[str] = []
    for item in disc:
        sid = str(item["id"])
        if sid not in inv_ids:
            errors.append(f"store '{sid}' discovered in code but missing from data_inventory.yaml")
    for store in inv.stores:
        if not store.path_pattern:
            errors.append(f"inventory entry '{store.id}' missing path_pattern")
        if not store.retention_rule_id:
            errors.append(f"inventory entry '{store.id}' missing retention_rule_id")
    return errors


def render_inventory_yaml(discovered: Sequence[Mapping[str, Any]]) -> str:
    doc = {
        "version": 1,
        "synthetic_label": "SYNTHETIC_MEDX_DATA_INVENTORY",
        "stores": sorted(discovered, key=lambda x: x["id"]),
    }
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False, allow_unicode=True)
