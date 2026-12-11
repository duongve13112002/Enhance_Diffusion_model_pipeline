"""Scripted count items in the V08 verifier wire shape (plain integers plus a typed status)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def typed_count_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    """A scripted count item in the V08 wire shape: plain integers plus their typed status.

    ``counted`` and ``source_counted`` get their ``*_count_status`` (``counted one by one``) unless
    the test names one; the old spellings still read: ``"unknown"`` is the integer ``0`` with the
    status ``cannot count`` and ``requested_number`` ``"none"`` is the placeholder ``0``.
    """

    out = dict(fields)
    if out.get("requested_number") == "none":
        out["requested_number"] = 0
    for name, status in (("counted", "count_status"), ("source_counted", "source_count_status")):
        if name not in out:
            continue
        if out[name] == "unknown":
            out[name] = 0
            out[status] = "cannot count"
        else:
            out.setdefault(status, "counted one by one")
    return out
