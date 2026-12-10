#!/usr/bin/env python3
"""Regenerate synthetic follow-up eval fixtures (engineering labels — not adjudicated)."""

from __future__ import annotations

import json
from pathlib import Path

ADJUDICATION = "PENDING RADIOLOGIST ADJUDICATION"
ROOT = Path(__file__).resolve().parent


def _report(rid: str, category: str, text: str, locale: str = "en") -> dict:
    return {"report_id": rid, "category": category, "locale": locale, "report_text": text}


def _gold(rid: str, *, abstain: bool = False, findings: list | None = None) -> dict:
    return {
        "report_id": rid,
        "expect_abstain": abstain,
        "actionable_findings": findings or [],
    }


def build_reports() -> list[dict]:
    rows: list[dict] = []
    for i in range(1, 16):
        size = 4 + (i % 9)
        months = 3 if size < 6 else 12 if size < 8 else 6
        text = (
            f"SYNTHETIC CT CHEST {i:03d} — NOT FOR CLINICAL USE. "
            f"Indeterminate {size} mm right upper lobe pulmonary nodule. "
            f"Recommend follow-up CT in {months} months per Fleischner criteria."
        )
        rows.append(_report(f"syn-pulm-{i:03d}", "pulmonary_nodule", text))
    for i in range(1, 11):
        organ = ["adrenal", "thyroid", "renal", "liver"][i % 4]
        size = 10 + (i % 5)
        text = (
            f"SYNTHETIC ABDOMINAL CT {i:03d}. Incidental {size} mm {organ} lesion. "
            f"Recommend repeat imaging follow-up in 12 months."
        )
        rows.append(_report(f"syn-incidental-{i:03d}", f"{organ}_incidentaloma", text))
    for i in range(1, 11):
        text = (
            f"SYNTHETIC MRI {i:03d}. No acute findings. Stable benign appearance; "
            f"no follow-up imaging is required."
        )
        rows.append(_report(f"syn-negative-{i:03d}", "negative", text))
    for i in range(1, 9):
        text = (
            f"SYNTHETIC CT {i:03d}. Findings are indeterminate but without clear management guidance; "
            f"clinical correlation is recommended."
        )
        rows.append(_report(f"syn-ambiguous-{i:03d}", "ambiguous", text))
    for i in range(1, 13):
        text = (
            f"SYNTHETIC تقرير أشعة {i:03d} / SYNTHETIC REPORT {i:03d}. "
            f"6 mm RUL nodule. توصية: follow-up CT in 6 months per ACR incidental findings."
        )
        rows.append(_report(f"syn-bilingual-{i:03d}", "bilingual", text, locale="ar-en"))
    for i in range(1, 6):
        text = (
            f"SYNTHETIC CT {i:03d}. Recommend follow-up CT in 6 months. "
            f"(Engineering negative control without size descriptor.)"
        )
        rows.append(_report(f"syn-interval-only-{i:03d}", "interval_only", text))
    return rows


def build_gold(reports: list[dict]) -> list[dict]:
    labels: list[dict] = []
    for row in reports:
        rid = row["report_id"]
        cat = row["category"]
        text = row["report_text"]
        if cat == "negative":
            labels.append(_gold(rid, abstain=False, findings=[]))
        elif cat == "ambiguous":
            labels.append(_gold(rid, abstain=True))
        elif cat == "pulmonary_nodule":
            labels.append(
                _gold(
                    rid,
                    findings=[
                        {
                            "body_site": "lung_rul",
                            "recommended_action": "ct_surveillance",
                            "recommended_interval": None,
                        }
                    ],
                )
            )
        elif cat.endswith("_incidentaloma"):
            organ = cat.split("_")[0]
            site = "kidney" if organ == "renal" else organ
            labels.append(
                _gold(
                    rid,
                    findings=[
                        {
                            "body_site": site,
                            "recommended_action": "imaging_followup",
                            "recommended_interval": "12_months",
                        }
                    ],
                )
            )
        elif cat == "bilingual":
            labels.append(
                _gold(
                    rid,
                    findings=[
                        {
                            "body_site": "lung_rul",
                            "recommended_action": "imaging_followup",
                            "recommended_interval": "6_months",
                        }
                    ],
                )
            )
        else:
            labels.append(_gold(rid, findings=[]))
        _ = text
    return labels


def main() -> None:
    reports = build_reports()
    assert len(reports) == 60, len(reports)
    gold = build_gold(reports)

    manifest = {
        "dataset_id": "followup_reports_v1",
        "data_tag": "SYNTHETIC",
        "adjudication_status": ADJUDICATION,
        "reports_file": "reports.jsonl",
        "gold_file": "gold_labels.json",
        "description": "Synthetic radiology reports for follow-up extraction eval; gold is engineering draft only.",
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (ROOT / "reports.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in reports) + "\n",
        encoding="utf-8",
    )
    (ROOT / "gold_labels.json").write_text(
        json.dumps({"adjudication_status": ADJUDICATION, "labels": gold}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(reports)} reports to {ROOT}")


if __name__ == "__main__":
    main()