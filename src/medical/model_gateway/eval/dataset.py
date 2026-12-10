"""Load follow-up eval fixtures — engineering gold labels remain pending radiologist sign-off."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

SYNTHETIC_DATA_TAG = "SYNTHETIC"
ADJUDICATION_PENDING = "PENDING RADIOLOGIST ADJUDICATION"


@dataclass(frozen=True)
class FollowUpReportCase:
    report_id: str
    category: str
    report_text: str
    locale: str


@dataclass(frozen=True)
class FollowUpGoldLabel:
    report_id: str
    expect_abstain: bool
    actionable_findings: List[Dict[str, Any]]


@dataclass(frozen=True)
class FollowUpEvalDataset:
    dataset_id: str
    data_tag: str
    adjudication_status: str
    reports: List[FollowUpReportCase]
    gold_by_id: Dict[str, FollowUpGoldLabel]

    @property
    def is_synthetic(self) -> bool:
        return self.data_tag.upper() == SYNTHETIC_DATA_TAG

    def validate_for_eval(self) -> None:
        if not self.reports:
            raise ValueError("dataset has no reports")
        if self.adjudication_status != ADJUDICATION_PENDING:
            raise ValueError("gold labels must remain pending radiologist adjudication for engineering eval")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def default_dataset_dir() -> Path:
    return _repo_root() / "fixtures" / "medical" / "eval" / "followup_reports_v1"


def load_followup_eval_dataset(root: Optional[Path] = None) -> FollowUpEvalDataset:
    root = root or default_dataset_dir()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"missing dataset manifest: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dataset_id = str(manifest.get("dataset_id") or "followup_reports_v1")
    data_tag = str(manifest.get("data_tag") or "")
    adjudication = str(manifest.get("adjudication_status") or ADJUDICATION_PENDING)

    reports_path = root / str(manifest.get("reports_file") or "reports.jsonl")
    reports: List[FollowUpReportCase] = []
    for line in reports_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        reports.append(
            FollowUpReportCase(
                report_id=str(row["report_id"]),
                category=str(row.get("category") or "unknown"),
                report_text=str(row["report_text"]),
                locale=str(row.get("locale") or "en"),
            )
        )

    gold_path = root / str(manifest.get("gold_file") or "gold_labels.json")
    gold_doc = json.loads(gold_path.read_text(encoding="utf-8"))
    gold_rows = gold_doc.get("labels") or []
    gold_by_id: Dict[str, FollowUpGoldLabel] = {}
    for row in gold_rows:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("report_id") or "")
        if not rid:
            continue
        gold_by_id[rid] = FollowUpGoldLabel(
            report_id=rid,
            expect_abstain=bool(row.get("expect_abstain")),
            actionable_findings=list(row.get("actionable_findings") or []),
        )

    ds = FollowUpEvalDataset(
        dataset_id=dataset_id,
        data_tag=data_tag,
        adjudication_status=adjudication,
        reports=reports,
        gold_by_id=gold_by_id,
    )
    ds.validate_for_eval()
    return ds