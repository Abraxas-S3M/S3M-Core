"""Local HTML workspace view — compare runs, metric evidence, completeness before headlines."""

from __future__ import annotations

import html
import json
from typing import Any, Dict, List, Mapping


def _metric_rows(metrics: List[Mapping[str, Any]]) -> str:
    rows = []
    for m in metrics:
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(m.get('metric_id')))}</td>"
            f"<td>{html.escape(str(m.get('headline_value')))}</td>"
            f"<td>{int(m.get('numerator', 0))}/{int(m.get('denominator', 0))}</td>"
            f"<td>{html.escape(str(m.get('completion_state')))}</td>"
            f"<td>{html.escape(str(m.get('missing_data_limitation') or ''))}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def _completeness_banner(metrics: List[Mapping[str, Any]]) -> str:
    for m in metrics:
        mid = str(m.get("metric_id") or "")
        if "incomplete" in mid or "follow_up" in mid:
            return (
                f"<p class='note'><strong>Completeness signal ({html.escape(mid)}):</strong> "
                f"{html.escape(str(m.get('headline_value')))} "
                f"({int(m.get('numerator', 0))}/{int(m.get('denominator', 0))}) — "
                "review before comparing headline scores.</p>"
            )
    return ""


def render_workspace_compare_page(
    *,
    left: Dict[str, Any],
    right: Dict[str, Any],
    comparison: Dict[str, Any],
) -> str:
    left_id = html.escape(str(left.get("run_id")))
    right_id = html.escape(str(right.get("run_id")))
    left_metrics = left.get("metrics") or []
    right_metrics = right.get("metrics") or []
    cmp_json = html.escape(json.dumps(comparison, indent=2, default=str))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>MEDX research workspace (synthetic)</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 1.25rem; }}
    .banner {{ background: #fff3cd; border: 1px solid #ffecb5; padding: 0.75rem; margin-bottom: 1rem; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 1rem; font-size: 0.9rem; }}
    th, td {{ border: 1px solid #dee2e6; padding: 0.35rem 0.5rem; text-align: left; }}
    th {{ background: #f8f9fa; }}
    .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }}
    pre {{ background: #f8f9fa; padding: 0.75rem; font-size: 0.8rem; overflow: auto; }}
    .note {{ background: #e7f1ff; padding: 0.5rem; border-left: 3px solid #0d6efd; }}
  </style>
</head>
<body>
  <h1>MEDX research workspace comparison</h1>
  <div class="banner">
    <strong>SYNTHETIC AGGREGATE RESEARCH ONLY</strong> — no patient identifiers.
    Reproducibility depends on manifest input and code versions.
  </div>
  <div class="grid">
    <section>
      <h2>Run {left_id}</h2>
      {_completeness_banner(left_metrics)}
      <table>
        <tr><th>Metric</th><th>Headline</th><th>Num/Denom</th><th>Completion</th><th>Limitation</th></tr>
        {_metric_rows(left_metrics)}
      </table>
    </section>
    <section>
      <h2>Run {right_id}</h2>
      {_completeness_banner(right_metrics)}
      <table>
        <tr><th>Metric</th><th>Headline</th><th>Num/Denom</th><th>Completion</th><th>Limitation</th></tr>
        {_metric_rows(right_metrics)}
      </table>
    </section>
  </div>
  <h3>Recorded comparison</h3>
  <pre>{cmp_json}</pre>
</body>
</html>"""


def render_manifest_reproduce_page(result: Mapping[str, Any]) -> str:
    body = html.escape(json.dumps(result, indent=2, default=str))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>Reproduce study run</title></head>
<body><h1>Manifest reproduction</h1><pre>{body}</pre></body></html>"""