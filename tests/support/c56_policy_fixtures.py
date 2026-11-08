"""Explicit policy fixture loaded from the committed script example, never inferred from text."""

from __future__ import annotations

import json
from pathlib import Path


def metric_targets() -> dict[str, float]:
    example = Path(__file__).resolve().parents[2] / "scripts/r3_e2e/metric_targets.example.json"
    return dict(json.loads(example.read_text(encoding="utf-8")))
