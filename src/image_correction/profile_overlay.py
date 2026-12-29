"""Deep merge of a profile overlay. A leaf module, so a caller does not import the flow renderer.

Python 3.10-safe and stdlib-only: ``vast_flow_profile`` imports it before the host venv exists.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any


def merge_overlay(base: dict[str, Any], overlay: Mapping[str, Any]) -> None:
    """Deep-merge ``overlay`` into ``base``; mappings merge, every other value is replaced."""

    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_overlay(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
