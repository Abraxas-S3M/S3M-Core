"""Gap report for MEDX compliance controls (MX-46)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

_GAP_STATUSES = frozenset({"partial", "planned", "organizational"})

_ORGANIZATIONAL_HUMAN_ITEMS: list[dict[str, str]] = [
    {
        "id": "ORG-SOC2-TYPE-II",
        "title": "SOC 2 Type II independent audit",
        "owner": "medx_quality",
        "status": "organizational",
        "notes": "Engage auditor after engineering evidence packs stabilize; not automatable in-repo.",
    },
    {
        "id": "ORG-HITRUST-CERT",
        "title": "HITRUST CSF validated assessment",
        "owner": "medx_security",
        "status": "organizational",
        "notes": "Requires validated assessor and production control environment.",
    },
    {
        "id": "ORG-PENTEST",
        "title": "Independent penetration test",
        "owner": "medx_security",
        "status": "organizational",
        "notes": "Third-party test against deployed tenant profile; findings tracked outside public repo.",
    },
    {
        "id": "ORG-ISO-13485",
        "title": "ISO 13485 quality management procedures",
        "owner": "medx_quality",
        "status": "organizational",
        "notes": "QMS SOPs, management review, and supplier controls live in operator QMS, not S3M-Core.",
    },
    {
        "id": "ORG-FDA-PRESUB",
        "title": "FDA pre-submission / SFDA consultation",
        "owner": "medx_regulatory",
        "status": "organizational",
        "notes": "Regulatory strategy and meeting minutes are confidential operator artifacts.",
    },
    {
        "id": "ORG-DHA-ATO",
        "title": "DHA ATO sponsor and assessor engagement",
        "owner": "medx_gov",
        "status": "organizational",
        "notes": "RMF package requires government sponsor; SSP placeholders exported via OSCAL tooling.",
    },
    {
        "id": "ORG-BAA-DPA",
        "title": "BAAs and cross-border data-transfer contracts",
        "owner": "medx_privacy",
        "status": "organizational",
        "notes": "Executed agreements with vendors and subprocessors; gateway encodes ZDR/BAA flags only.",
    },
    {
        "id": "ORG-PRIVATE-REPO",
        "title": "Production deployment from private repository",
        "owner": "medx_engineering",
        "status": "organizational",
        "notes": "S3M-Core remains public synthetic engineering; hospital production builds use private fork.",
    },
]


def iter_gap_controls(controls_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Return control rows whose implementation status is not fully ``implemented``."""
    out: list[dict[str, Any]] = []
    for ctrl in controls_doc.get("controls") or []:
        if not isinstance(ctrl, dict):
            continue
        status = str(ctrl.get("status", ""))
        if status in _GAP_STATUSES:
            out.append(ctrl)
    return sorted(out, key=lambda c: str(c.get("id", "")))


def render_gaps_markdown(controls_doc: dict[str, Any]) -> str:
    """Render ``docs/medical/compliance/GAPS.md`` body."""
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    gaps = iter_gap_controls(controls_doc)
    lines = [
        "# MEDX compliance gaps (MX-46)",
        "",
        "DRAFT — tracks controls marked `partial`, `planned`, or `organizational` in",
        "`configs/medical/compliance_controls.yaml`, plus operator-only obligations.",
        "",
        f"_Generated: {generated}_",
        "",
        "## Register gaps",
        "",
    ]
    if not gaps:
        lines.append("_No register gaps — all mapped controls marked implemented._")
    else:
        lines.append("| Control ID | Status | Framework | Owner | Title |")
        lines.append("| --- | --- | --- | --- | --- |")
        for ctrl in gaps:
            lines.append(
                "| {id} | {status} | {fw} | {owner} | {title} |".format(
                    id=ctrl.get("id", ""),
                    status=ctrl.get("status", ""),
                    fw=ctrl.get("framework", ""),
                    owner=ctrl.get("owner", ""),
                    title=str(ctrl.get("title", "")).replace("|", "\\|"),
                )
            )
    lines.extend(["", "## Human / organizational obligations", ""])
    lines.append("| ID | Status | Owner | Title | Notes |")
    lines.append("| --- | --- | --- | --- | --- |")
    for item in _ORGANIZATIONAL_HUMAN_ITEMS:
        lines.append(
            "| {id} | {status} | {owner} | {title} | {notes} |".format(
                **{k: str(item.get(k, "")).replace("|", "\\|") for k in item}
            )
        )
    lines.append("")
    return "\n".join(lines)
