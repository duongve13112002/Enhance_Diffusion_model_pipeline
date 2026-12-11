"""Scripted count items in the blind verifier wire shape (decision 940, V12 and later).

A count item carries only what the verifier saw: the counted integer and its typed status (plus the
SOURCE pair of a relative row). The requested form, the requested number and the answer are the
application's, so they are not on the wire.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def typed_count_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    """A scripted count item in the blind wire shape: plain integers plus their typed status.

    ``counted`` and ``source_counted`` get their ``*_count_status`` (``counted one by one``) unless
    the test names one; the old spelling ``"unknown"`` is the integer ``0`` with the status
    ``cannot count``. The retired keys (``requested_form``, ``requested_number``, ``answer``) are
    dropped: the application derives them from the checked reading.
    """

    # The retired wire spellings a scripted item may still carry: the model is no longer asked.
    retired = frozenset(["requested_form", "requested_number", "answer"])
    out = {key: value for key, value in fields.items() if key not in retired}
    for name, status in (("counted", "count_status"), ("source_counted", "source_count_status")):
        if name not in out:
            continue
        if out[name] == "unknown":
            out[name] = 0
            out[status] = "cannot count"
        else:
            out.setdefault(status, "counted one by one")
    return out
