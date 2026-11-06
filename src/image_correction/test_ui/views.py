"""Read-only projections of a stage's stored evidence for the page (R-267).

A generation stage has no details route with the planner and verifier facts, but the driver wrote
the service's own job record (``job.json``), the terminal row and ``timing.json`` for the case.
This module projects those into the same slots an edit stage's details document has (verdict,
requirements, preservation, stage timings) plus the references sent and the status. A part the
evidence does not hold is ``None`` and the page says "not exposed by the service"; nothing is
filled in, guessed or invented, and every slot is size-bounded.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Final

# Safety-bound: how much of any one slot is passed to the page.
_MAX_SLOT_BYTES: Final = 65_536


def _bounded(value: object) -> Any:
    if value is None:
        return None
    try:
        size = len(json.dumps(value, ensure_ascii=True, allow_nan=False))
    except (TypeError, ValueError):
        return None
    return value if size <= _MAX_SLOT_BYTES else {"truncated": True, "bytes": size}


def _mapping(value: object) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _selected(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The ranking entry of the selected candidate (else the first), if the record has one."""

    ranking = record.get("ranking")
    if not isinstance(ranking, Sequence) or isinstance(ranking, str | bytes):
        return None
    entries = [item for item in ranking if isinstance(item, Mapping)]
    result = _mapping(record.get("result"))
    wanted = None if result is None else result.get("selected_candidate")
    for item in entries:
        if wanted is not None and item.get("candidate_index") == wanted:
            return item
    return entries[0] if entries else None


def _verdict(record: Mapping[str, Any], selected: Mapping[str, Any] | None) -> Any:
    result = _mapping(record.get("result"))
    if result is None:
        return None
    if selected is not None and selected.get("unverifiable") is True:
        outcome = "unverified"
    elif result.get("passed") is True:
        outcome = "pass"
    elif result.get("passed") is False:
        outcome = "fail"
    else:
        outcome = None
    return _bounded(
        {
            "outcome": outcome,
            "selected_candidate": result.get("selected_candidate"),
            "selection_status": result.get("selection_status"),
            "status": result.get("status"),
            "passed": result.get("passed"),
            "reason_codes": result.get("reason_codes"),
        }
    )


def _requirements(record: Mapping[str, Any], selected: Mapping[str, Any] | None) -> Any:
    if selected is None and "ledger_sha256" not in record:
        return None
    selected = selected or {}
    return _bounded(
        {
            "ledger_sha256": record.get("ledger_sha256"),
            "planner": _mapping(record.get("planner")),
            "mandatory_total": selected.get("mandatory_total"),
            "mandatory_satisfied": selected.get("mandatory_satisfied"),
            "unverifiable_count": selected.get("unverifiable_count"),
            "violated_count": selected.get("violated_count"),
            # The service stores counts and a ledger digest, not the requirement texts.
            "list": None,
        }
    )


def generation_details(job: object, timing: object, terminal: object) -> dict[str, Any] | None:
    """The details slots of a generation case from ``job.json``, ``timing.json`` and the row."""

    document = _mapping(job)
    record = None if document is None else _mapping(document.get("record"))
    row = _mapping(terminal)
    if record is None:
        return None
    selected = _selected(record)
    timings = _mapping(timing)
    timeline = record.get("timeline")
    references = {
        "sent": _mapping(record.get("reference_send")),
        "trim": None if row is None else row.get("reference_trim"),
    }
    return {
        "source": "job_record",
        "status": _bounded(
            {
                "state": None if document is None else document.get("state"),
                "reason_code": None if document is None else document.get("reason_code"),
                "failure": record.get("failure"),
                "status": None if row is None else row.get("status"),
            }
        ),
        "verdict": _verdict(record, selected),
        "requirements": _requirements(record, selected),
        "preservation": None,
        "references": _bounded(references if any(references.values()) else None),
        "stage_timings": _bounded(
            None
            if timings is None and not isinstance(timeline, list)
            else {
                "timeline": timeline if isinstance(timeline, list) else None,
                "driver_wall_seconds": (
                    None if timings is None else timings.get("driver_wall_seconds")
                ),
                "enhancement": None if timings is None else timings.get("enhancement_timing"),
            }
        ),
    }
