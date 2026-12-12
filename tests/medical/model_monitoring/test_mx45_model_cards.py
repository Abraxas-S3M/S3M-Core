"""MX-45 — model cards use placeholders, never invented performance numbers."""

from __future__ import annotations

import re
from pathlib import Path

from scripts.medical import model_cards


def test_model_cards_contain_placeholders_not_scores(tmp_path: Path) -> None:
    out = tmp_path / "cards"
    paths = model_cards.generate_all(out_dir=out)
    assert paths
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "_PENDING_EVAL_" in text
        assert "DRAFT — clinician review required" in text
        assert not re.search(r"\b99\.[0-9]+%\b", text)
