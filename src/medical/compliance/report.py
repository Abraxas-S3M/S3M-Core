"""Render markdown and HTML compliance evidence reports for operator review."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def render_compliance_report(
    registry: dict[str, Any],
    controls_doc: dict[str, Any],
    *,
    validation_errors: list[str] | None = None,
) -> tuple[str, str]:
    """Return ``(markdown, html)`` summary of registry size and control evidence."""
    modules = registry.get("modules") or {}
    controls = controls_doc.get("controls") or []
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    status = "FAIL" if validation_errors else "PASS"

    md_lines = [
        "# MEDX compliance evidence report (MX-33)",
        "",
        f"- Generated: {generated}",
        f"- Validation: **{status}**",
        f"- Intended-use registry modules: **{len(modules)}**",
        f"- Mapped controls: **{len(controls)}**",
        "",
    ]
    if validation_errors:
        md_lines.append("## Validation errors")
        for err in validation_errors:
            md_lines.append(f"- {err}")
        md_lines.append("")

    md_lines.extend(["## Controls by framework", ""])
    by_fw: dict[str, list[dict[str, Any]]] = {}
    for ctrl in controls:
        if isinstance(ctrl, dict):
            by_fw.setdefault(str(ctrl.get("framework", "unknown")), []).append(ctrl)
    for framework in sorted(by_fw):
        md_lines.append(f"### {framework}")
        for ctrl in sorted(by_fw[framework], key=lambda c: str(c.get("id", ""))):
            md_lines.append(
                f"- **{ctrl.get('id')}** — {ctrl.get('title')} "
                f"(owner: {ctrl.get('owner')}, status: {ctrl.get('status', '')})"
            )
        md_lines.append("")

    html_parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8"/>',
        "<title>MEDX compliance evidence</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:2rem;max-width:960px}",
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:.4rem}",
        ".fail{color:#a00}.pass{color:#060}</style></head><body>",
        "<h1>MEDX compliance evidence report (MX-33)</h1>",
        f"<p>Generated: {_esc(generated)}</p>",
        f'<p>Validation: <strong class="{"fail" if validation_errors else "pass"}">{_esc(status)}</strong></p>',
        f"<p>Registry modules: {len(modules)} · Controls: {len(controls)}</p>",
    ]
    if validation_errors:
        html_parts.append("<h2>Validation errors</h2><ul>")
        for err in validation_errors:
            html_parts.append(f"<li>{_esc(err)}</li>")
        html_parts.append("</ul>")

    html_parts.append("<h2>Controls</h2><table><thead><tr>")
    for col in ("id", "framework", "title", "owner", "status", "evidence"):
        html_parts.append(f"<th>{_esc(col)}</th>")
    html_parts.append("</tr></thead><tbody>")
    for ctrl in controls:
        if not isinstance(ctrl, dict):
            continue
        ev = ctrl.get("evidence") or []
        ev_text = "; ".join(
            f"{e.get('type', 'file')}:{e.get('ref') or e.get('path')}" for e in ev if isinstance(e, dict)
        )
        html_parts.append("<tr>")
        for val in (
            ctrl.get("id"),
            ctrl.get("framework"),
            ctrl.get("title"),
            ctrl.get("owner"),
            ctrl.get("status"),
            ev_text,
        ):
            html_parts.append(f"<td>{_esc(str(val or ''))}</td>")
        html_parts.append("</tr>")
    html_parts.append("</tbody></table></body></html>")

    return "\n".join(md_lines), "".join(html_parts)
