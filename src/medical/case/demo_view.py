"""Minimal HTML demo view for historical MEDX checkpoint inspection."""

from __future__ import annotations

import html
import json
from typing import Any, Mapping


def render_historical_demo_page(snapshot: Mapping[str, Any]) -> str:
    mode = str(snapshot.get("mode") or "historical")
    cp = snapshot.get("checkpoint") or {}
    label = html.escape(str(cp.get("label") or "current"))
    return_href = html.escape(str(snapshot.get("return_to_current_href") or "#"))
    chart_json = html.escape(json.dumps(snapshot.get("chart") or {}, indent=2, default=str))
    banner = (
        f'<div class="banner historical">Historical checkpoint: <strong>{label}</strong> '
        f'— workflow actions disabled. <a href="{return_href}">Return to current chart</a></div>'
        if mode == "historical"
        else '<div class="banner current">Current chart — workflow enabled.</div>'
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>MEDX historical replay (synthetic)</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 1.5rem; }}
    .banner.historical {{ background: #fff3cd; padding: 0.75rem; border: 1px solid #e0c060; }}
    .banner.current {{ background: #d1e7dd; padding: 0.75rem; border: 1px solid #a3cfbb; }}
    pre {{ background: #f8f9fa; padding: 1rem; overflow: auto; }}
  </style>
</head>
<body>
  <h1>MEDX case replay demo</h1>
  {banner}
  <pre>{chart_json}</pre>
</body>
</html>"""