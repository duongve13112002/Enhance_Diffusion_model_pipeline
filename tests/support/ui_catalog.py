"""Test helper for entries of the R3 test UI catalog (test only)."""

from __future__ import annotations

from typing import Any


def per_flow(entry: dict[str, Any]) -> dict[str, Any]:
    """``entry`` with an integer ``paid.calls_per_run`` written out for each of its flows.

    The catalog states one value per flow; most gate tests need only one number, so they pass an
    integer. A mapping, and an entry without a paid block, stay as they are."""

    paid = entry.get("paid")
    if not isinstance(paid, dict) or type(paid.get("calls_per_run")) is not int:
        return entry
    calls = dict.fromkeys(entry["flows"], paid["calls_per_run"])
    return entry | {"paid": paid | {"calls_per_run": calls}}
