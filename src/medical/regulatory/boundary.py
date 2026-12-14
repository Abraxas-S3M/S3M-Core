"""Device vs non-device boundary enforcement for MEDX modules (MX-37)."""

from __future__ import annotations

import functools
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Literal, TypeVar

import yaml

_REPO = Path(__file__).resolve().parents[3]
_INTENDED_USE_DIR = _REPO / "docs" / "medical" / "intended_use"
_CONFIG_PATH = _REPO / "configs" / "medical" / "regulatory_boundary.yaml"

RegulatoryClass = Literal[
    "non_device_cds",
    "general_wellness",
    "administrative",
    "device_candidate",
    "research_only",
]
Audience = Literal["hcp", "patient", "both", "operator"]

ROUTE_INTENDED_USE_ALIASES: Dict[str, str] = {
    "cds_hooks": "smart_interop",
    "consent": "consent_engine",
    "imaging_operational": "imaging_follow_up",
    "workflow": "care_plans",
    "workflow_demo": "care_episode",
    "findings": "precision_diagnostics",
    "forecast": "precision",
    "hospital_launch": "military",
    "i18n": "knowledge",
    "identity": "crypto",
    "enterprise_identity": "identity",
    "pilot": "research_lab",
    "research": "federated_research",
    "silent_pilot": "research_lab",
    "site_policy": "military",
    "synthetic_case": "patient_inputs",
    "system": "model_gateway",
    "audit": "platform_audit",
    "patients": "console",
}

ALLOWED_REGULATORY_CLASSES = frozenset(
    {"non_device_cds", "general_wellness", "administrative", "device_candidate", "research_only"}
)
ALLOWED_AUDIENCES = frozenset({"hcp", "patient", "both", "operator"})

RECOMMENDATION_OPENAPI_MODELS: frozenset[str] = frozenset(
    {
        "PersonalizedDiagnosticProfile",
        "ScoreRoutesResponse",
        "RouteExplanationResponse",
        "InteractionScreenResponse",
        "PgxRecommendation",
        "EvaluateInterventionResponse",
        "LiteratureQueryResponse",
        "LiteratureEvidenceResponse",
        "CdsHookCardsResponse",
    }
)

F = TypeVar("F", bound=Callable[..., Any])


class RegulatoryBoundaryError(PermissionError):
    """Raised when release or device-candidate execution violates boundary policy."""


@dataclass(frozen=True)
class RegulatoryFunctionMeta:
    module: str
    audience: Audience
    endpoint_name: str


_REGISTRY: Dict[str, RegulatoryFunctionMeta] = {}


def regulatory_function(*, module: str, audience: Audience) -> Callable[[F], F]:
    """Register a recommendation endpoint for boundary audits and optional runtime checks."""

    def decorator(fn: F) -> F:
        _REGISTRY[fn.__name__] = RegulatoryFunctionMeta(
            module=module,
            audience=audience,
            endpoint_name=fn.__name__,
        )

        @functools.wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            return await fn(*args, **kwargs)

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            return fn(*args, **kwargs)

        if inspect.iscoroutinefunction(fn):
            return async_wrapper  # type: ignore[return-value]
        return sync_wrapper  # type: ignore[return-value]

    return decorator


def list_registered_regulatory_functions() -> Iterable[RegulatoryFunctionMeta]:
    return _REGISTRY.values()


def repo_root() -> Path:
    return _REPO


def load_regulatory_boundary_config(path: Path | None = None) -> Dict[str, Any]:
    cfg_path = path or _CONFIG_PATH
    if not cfg_path.is_file():
        return {"mode": "synthetic_engineering", "modules": {}}
    return yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}


def _intended_use_stem_for_module(module_key: str) -> str:
    """Map intended-use `module` field or route alias to YAML filename stem."""
    stem = ROUTE_INTENDED_USE_ALIASES.get(module_key, module_key)
    if stem == "medx_rpm":
        return "rpm"
    return stem


def load_all_intended_use_docs() -> Dict[str, Dict[str, Any]]:
    docs: Dict[str, Dict[str, Any]] = {}
    for path in sorted(_INTENDED_USE_DIR.glob("*.yaml")):
        if path.name == "_schema.yaml":
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(doc, dict):
            continue
        stem = path.stem
        docs[stem] = doc
        module_name = str(doc.get("module") or stem)
        docs.setdefault(module_name, doc)
    return docs


def get_intended_use_doc(module: str) -> Dict[str, Any]:
    docs = load_all_intended_use_docs()
    stem = _intended_use_stem_for_module(module)
    doc = docs.get(stem) or docs.get(module)
    if doc is None:
        raise KeyError(f"no intended-use document for module={module}")
    return doc


def intended_use_module_for_route(route_module_stem: str) -> str:
    """`medical_foo_routes.py` stem `foo` → intended-use YAML stem."""
    return _intended_use_stem_for_module(route_module_stem)


def assert_release_allowed(module: str, audience: str, approval_ref: str | None) -> None:
    """
    Block patient-audience release for CDS/device-candidate modules without clinician approval reference.
    Mission: keeps patient-facing channels from primary reliance on draft algorithms.
    """
    doc = get_intended_use_doc(module)
    aud = str(audience)
    needs_approval = bool(doc.get("patient_release_requires_clinician_approval"))
    reg_class = str(doc.get("regulatory_class") or "")
    patient_channel = aud in ("patient", "both")
    if patient_channel and reg_class in ("non_device_cds", "device_candidate"):
        if needs_approval and not (approval_ref and approval_ref.strip()):
            raise RegulatoryBoundaryError(
                f"patient release for module={module} requires clinician approval reference"
            )
    if patient_channel and needs_approval and not (approval_ref and approval_ref.strip()):
        raise RegulatoryBoundaryError(
            f"patient release for module={module} requires clinician approval reference"
        )


def device_candidate_allowed(module: str, *, config: Dict[str, Any] | None = None) -> bool:
    """False in clinical mode when module is device_candidate without clearance_ref."""
    doc = get_intended_use_doc(module)
    if str(doc.get("regulatory_class")) != "device_candidate":
        return True
    cfg = config if config is not None else load_regulatory_boundary_config()
    mode = str(cfg.get("mode") or "synthetic_engineering")
    if mode != "clinical":
        return True
    module_overrides = (cfg.get("modules") or {}).get(_intended_use_stem_for_module(module)) or {}
    clearance = doc.get("clearance_ref") or module_overrides.get("clearance_ref")
    return bool(clearance and str(clearance).strip())


def require_device_candidate_allowed(module: str) -> None:
    if not device_candidate_allowed(module):
        raise RegulatoryBoundaryError(
            f"device_candidate module={module} blocked in clinical mode without clearance_ref"
        )
