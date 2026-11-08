"""Explicit paths for synthetic projections of the immutable historical WP13 fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Test-only case identifiers and requested evaluation routes, never derived from prompt text.
CASE_PATHS = {
    "vi-ceramic-cup": "qwen_path",
    "vi-market-count": "qwen_path",
    "zh-cats-window": "qwen_path",
    "zh-bridge-text": "qwen_path",
    "ja-hat-lettering": "qwen_path",
    "mixed-umbrella": "qwen_path",
    "tags-portrait": "deterministic_path",
    "json-nested-escaped": "deterministic_path",
    "xml-attributes": "qwen_path",
    "en-repeated-cup": "qwen_path",
    "en-quoted-sign": "qwen_path",
    "en-injection-as-content": "qwen_path",
    "vi-mug": "qwen_path",
    "json-lake": "qwen_path",
    "zh-mug": "qwen_path",
    "xml-umbrella": "qwen_path",
    "tags-mug": "qwen_path",
}


def labelled_fixture(name: str) -> dict[str, Any]:
    path = Path(__file__).resolve().parents[1] / "fixtures" / name
    document = json.loads(path.read_text(encoding="utf-8"))
    return {
        **document,
        "cases": [
            {**case, "evaluation_path": CASE_PATHS[case["id"]]} for case in document["cases"]
        ],
    }
