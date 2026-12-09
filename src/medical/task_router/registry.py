"""Producer catalog — registration is independent of model execution eligibility."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from src.medical.adapters.registry import adapter_status_map
from src.medical.admission import evaluate_model_admission
from src.medical.config import load_task_router_config
from src.medical.registry import MedxModelRegistry


@dataclass(frozen=True)
class ProducerRegistration:
    producer_id: str
    producer_version: str
    supported_tasks: frozenset[str]
    input_requirements: Dict[str, Any]
    output_contract_version: str
    execution_mode: str
    timeout_ms: int
    adapter_id: Optional[str] = None
    model_id: Optional[str] = None
    fallback_only: bool = False
    registration_only: bool = False
    controlled_failure: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "producer_id": self.producer_id,
            "producer_version": self.producer_version,
            "supported_tasks": sorted(self.supported_tasks),
            "input_requirements": dict(self.input_requirements),
            "output_contract_version": self.output_contract_version,
            "execution_mode": self.execution_mode,
            "timeout_ms": self.timeout_ms,
            "adapter_id": self.adapter_id,
            "model_id": self.model_id,
            "fallback_only": self.fallback_only,
            "registration_only": self.registration_only,
            "controlled_failure": self.controlled_failure,
        }


@dataclass
class ProducerEligibility:
    producer_id: str
    registered: bool
    execution_eligible: bool
    exclusion_reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "producer_id": self.producer_id,
            "registered": self.registered,
            "execution_eligible": self.execution_eligible,
            "exclusion_reasons": list(self.exclusion_reasons),
        }


class MedxProducerRegistry:
    """Loads producers from server YAML; adapters must exist in medx_sources registry."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        doc = config if config is not None else load_task_router_config()
        self._policy_version = str(doc.get("policy_version") or "")
        self._tasks = dict(doc.get("tasks") or {})
        self._producers = self._parse_producers(doc.get("producers") or [])
        self._adapter_names = set(adapter_status_map().keys())

    @staticmethod
    def _parse_producers(rows: List[Any]) -> Dict[str, ProducerRegistration]:
        out: Dict[str, ProducerRegistration] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("producer_id") or "").strip()
            if not pid:
                continue
            tasks = frozenset(str(t) for t in (row.get("supported_tasks") or []) if str(t).strip())
            out[pid] = ProducerRegistration(
                producer_id=pid,
                producer_version=str(row.get("producer_version") or "0.0.0"),
                supported_tasks=tasks,
                input_requirements=dict(row.get("input_requirements") or {}),
                output_contract_version=str(row.get("output_contract_version") or ""),
                execution_mode=str(row.get("execution_mode") or "deterministic"),
                timeout_ms=int(row.get("timeout_ms") or 5000),
                adapter_id=(str(row["adapter_id"]).strip() if row.get("adapter_id") else None),
                model_id=(str(row["model_id"]).strip() if row.get("model_id") else None),
                fallback_only=bool(row.get("fallback_only")),
                registration_only=bool(row.get("registration_only")),
                controlled_failure=(
                    str(row["controlled_failure"]) if row.get("controlled_failure") else None
                ),
            )
        return out

    @property
    def policy_version(self) -> str:
        return self._policy_version

    def task_spec(self, task_id: str) -> Optional[Dict[str, Any]]:
        spec = self._tasks.get(task_id)
        return dict(spec) if isinstance(spec, dict) else None

    def list_registered_ids(self) -> List[str]:
        return sorted(self._producers.keys())

    def get(self, producer_id: str) -> Optional[ProducerRegistration]:
        return self._producers.get(producer_id)

    def producers_for_task(self, task_id: str) -> List[ProducerRegistration]:
        return [p for p in self._producers.values() if task_id in p.supported_tasks]

    def evaluate_execution_eligibility(
        self,
        producer: ProducerRegistration,
        *,
        registry: Optional[MedxModelRegistry] = None,
    ) -> ProducerEligibility:
        reasons: List[str] = []
        if producer.registration_only:
            reasons.append("registration_only")
        if producer.adapter_id and producer.adapter_id not in self._adapter_names:
            reasons.append(f"adapter_not_in_server_config:{producer.adapter_id}")
        execution_eligible = len(reasons) == 0
        if producer.execution_mode == "model":
            if not producer.model_id:
                reasons.append("model_mode_missing_model_id")
                execution_eligible = False
            else:
                verdict = evaluate_model_admission(producer.model_id, registry)
                if not verdict.inference_allowed:
                    reasons.append("model_inference_not_allowed")
                    execution_eligible = False
        return ProducerEligibility(
            producer_id=producer.producer_id,
            registered=True,
            execution_eligible=execution_eligible,
            exclusion_reasons=reasons,
        )

    def adapter_registered(self, adapter_id: str) -> bool:
        return adapter_id in self._adapter_names