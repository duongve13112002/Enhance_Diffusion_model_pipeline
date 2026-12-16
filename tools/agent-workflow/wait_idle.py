"""The idle threshold of `interactive_worker.py wait` (n7idle): one validator for the role key of every backend.

`wait_idle_minutes` is the number of minutes without a progress signal after which `wait` reports a console worker idle
at its prompt (exit 6). A Claude role in worker_profiles.json, an agy role in agy_profiles.json and a Codex role in
codex_profiles.json carry it; `start` stores the role's value in the worker row, so a later edit of a profile file
never changes a running worker. cli_worker.py, agy_backend.py and codex_backend.py load this file by path (the scripts
run without a package) and wrap its ValueError in their own refusal.
"""

from __future__ import annotations

import contextlib
import math
from typing import Any

KEY = "wait_idle_minutes"  # artifact-bound: the role key in the three profile files and the worker row


def minutes(value: Any) -> float:
    """A finite number of minutes above zero (int or float, never a bool; an int too large for a float is refused,
    since JSON allows one). ValueError otherwise."""
    result = math.nan
    if not isinstance(value, bool) and isinstance(value, (int, float)):
        with contextlib.suppress(OverflowError):
            result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"expected a positive finite number of minutes: {value!r}")
    return result
