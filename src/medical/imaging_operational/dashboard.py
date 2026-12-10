"""Scoped team operational dashboard — trends and workload breakdown."""

from __future__ import annotations

import html
import json
from typing import Any, Dict, List


def _trend_rows(history: List[Dict[str, Any]]) -> str:
    rows = []
    for run in history[:6]:
        metrics = run.get("metrics") or []
        ack = next((m for m in metrics if m.get("metric_id") == "time_to_acknowledgment"), {})
        overdue = next((m for m in metrics if m.get("metric_id") == "overdue_follow_up"), {})
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(run.get('run_id')))}</td>"
            f"<td>{html.escape(str(run.get('created_at') or run.get('snapshot_at')))}</td>"
            f"<td>{html.escape(str(ack.get('headline_value')))}</td>"
            f"<td>{html.escape(str(overdue.get('headline_value')))}</td>"
            f"<td>{html.escape(str(run.get('superseded_by') or ''))}</td>"
            "</tr>"
        )
    return "\n".join(rows) if rows else "<tr><td colspan='5'>No prior scorecards</td></tr>"


def _workload_rows(scorecard: Dict[str, Any]) -> str:
    rows = []
    for m in scorecard.get("metrics") or []:
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(m.get('metric_id')))}</td>"
            f"<td>{html.escape(str(m.get('headline_value')))}</td>"
            f"<td>{int(float(m.get('numerator', 0)))}/{int(float(m.get('denominator', 0)))}</td>"
            f"<td>{html.escape(str(m.get('completion_state')))}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def render_team_dashboard(
    *,
    scorecard: Dict[str, Any],
    history: List[Dict[str, Any]],
    simulation: Dict[str, Any] | None = None,
) -> str:
    coverage = scorecard.get("coverage") or {}
    incomplete = coverage.get("incomplete_data_visible")
    banner = (
        "<p class='warn'><strong>Incomplete data coverage</strong> — review episode coverage gaps before trending.</p>"
        if incomplete
        else ""
    )
    sim_block = ""
    if simulation:
        sim_json = html.escape(json.dumps(simulation, indent=2, default=str))
        sim_block = f"<h3>Coverage simulation ({html.escape(str(simulation.get('simulation_label')))})</h3><pre>{sim_json}</pre>"
    wf = scorecard.get("workflow_time_totals") or {}
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>MEDX imaging operational scorecard (synthetic)</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 1.25rem; }}
    .banner {{ background: #fff3cd; border: 1px solid #ffecb5; padding: 0.75rem; margin-bottom: 1rem; }}
    .warn {{ background: #e7f1ff; border-left: 3px solid #0d6efd; padding: 0.5rem; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 1rem; font-size: 0.9rem; }}
    th, td {{ border: 1px solid #dee2e6; padding: 0.35rem 0.5rem; text-align: left; }}
    th {{ background: #f8f9fa; }}
    pre {{ background: #f8f9fa; padding: 0.75rem; font-size: 0.8rem; overflow: auto; }}
  </style>
</head>
<body>
  <h1>Imaging follow-up operational scorecard</h1>
  <div class="banner">
    <strong>{html.escape(str(scorecard.get('synthetic_label')))}</strong> — care-team operational metrics only.
    Not research cohort or silent-pilot evaluation.
  </div>
  {banner}
  <p>Team: <strong>{html.escape(str(scorecard.get('care_team_id')))}</strong>
     | Policy: {html.escape(str(scorecard.get('policy_version')))}
     | Snapshot: {html.escape(str(scorecard.get('snapshot_at')))}</p>
  <h2>Current workload breakdown</h2>
  <table>
    <tr><th>Metric</th><th>Value</th><th>Num/Denom</th><th>Completion</th></tr>
    {_workload_rows(scorecard)}
  </table>
  <h2>Workflow time split (ms)</h2>
  <p>Elapsed workflow: {int(wf.get('elapsed_workflow_ms', 0))} |
     Waiting source intake: {int(wf.get('wait_source_intake_ms', 0))} |
     System recovery: {int(wf.get('wait_system_recovery_ms', 0))}</p>
  <h2>Scorecard trend (preserved history)</h2>
  <table>
    <tr><th>Run</th><th>Created</th><th>Ack median (min)</th><th>Overdue</th><th>Superseded by</th></tr>
    {_trend_rows(history)}
  </table>
  {sim_block}
</body>
</html>"""