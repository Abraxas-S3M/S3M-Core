"""Clinician-facing HTML for synthetic forecast comparison — no clinical actions."""

from __future__ import annotations

import html
import json
from typing import Any, Mapping


def render_forecast_demo_page(comparison: Mapping[str, Any]) -> str:
    label = html.escape(str(comparison.get("synthetic_label") or "MEDX forecast demo"))
    body = html.escape(json.dumps(comparison, indent=2, default=str))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>MEDX forecast ledger demo (synthetic)</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 1.5rem; max-width: 960px; }}
    .banner {{ background: #e7f1ff; border: 1px solid #9ec5fe; padding: 0.75rem; margin-bottom: 1rem; }}
    pre {{ background: #f8f9fa; padding: 1rem; overflow: auto; font-size: 0.85rem; }}
  </style>
</head>
<body>
  <h1>MEDX forecast comparison</h1>
  <div class="banner">
    <strong>{label}</strong> — simulated outcome only. Scores are not clinical recommendations.
  </div>
  <pre>{body}</pre>
</body>
</html>"""