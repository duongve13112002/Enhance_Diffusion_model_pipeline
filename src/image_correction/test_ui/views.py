"""Read-only projections of a stage's stored evidence for the page (R-267).

The UI joins the generation job's held planner rows to the driver's selected-candidate record.
The job record, terminal row and timing document also supply the verdict, references and times.
Missing evidence stays unavailable, and the projection bounds each display slot.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from pydantic import TypeAdapter, ValidationError

from image_correction.contracts import RegistryId
from image_correction.generation_jobs import requirement_verdict_candidate
from image_correction.generation_reference_send import reference_send_problem
from image_correction.test_ui.outcome import clean_token

# Safety-bound: how much of any one slot is passed to the page.
_MAX_SLOT_BYTES: Final = 65_536
_REGISTRY_ID: Final = TypeAdapter(RegistryId)
_ROW_FIELDS: Final = ("verdict", "verifier_status", "reason", "reason_truncated", "reason_codes")
_VERDICT_STATUS: Final = {
    "satisfied": ("met", "unknown"),
    "violated": ("not_met",),
    "unverifiable": ("unknown",),
    "not_applicable": ("not_applicable",),
}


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


def _verifier_rows(value: object) -> dict[str, dict[str, Any]] | None:
    if not isinstance(value, list):
        return None
    rows: dict[str, dict[str, Any]] = {}
    for row in value:
        if not isinstance(row, Mapping):
            return None
        identifier, status = row.get("requirement_id"), row.get("verifier_status")
        codes = row.get("reason_codes")
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in rows
            or not isinstance(status, str)
            or status not in _VERDICT_STATUS
            or row.get("verdict") not in _VERDICT_STATUS[status]
            or not isinstance(row.get("reason"), str)
            or type(row.get("reason_truncated")) is not bool
            or not isinstance(codes, list)
            or not all(isinstance(code, str) for code in codes)
        ):
            return None
        rows[identifier] = {key: row[key] for key in _ROW_FIELDS}
    return rows


def _merged_requirements(
    held: Sequence[Mapping[str, Any]] | None, rows: dict[str, dict[str, Any]] | None
) -> tuple[object, str | None]:
    if held is None and rows is None:
        return None, None
    pending = dict(rows or {})
    merged = []
    for requirement in held or ():
        row = pending.pop(requirement["id"], {})
        folded = requirement["folded_carrier"]
        merged.append({**requirement, **({} if folded else row)})
    for identifier, row in pending.items():
        merged.append({"id": identifier, **row})
    bounded = _bounded(merged)
    if isinstance(bounded, list):
        return bounded, None
    for item in merged:
        if item.get("reason"):
            item.update(reason="", reason_truncated=True)
    bounded = _bounded(merged)
    if isinstance(bounded, list):
        return bounded, None
    return None, "ui_limit"


def _requirements(
    record: Mapping[str, Any],
    selected: Mapping[str, Any] | None,
    held: Sequence[Mapping[str, Any]] | None,
    held_omitted: str | None,
) -> Any:
    block = _mapping(record.get("requirement_verdicts"))
    if selected is None and "ledger_sha256" not in record and held is None and block is None:
        return None
    selected = selected or {}
    binding = requirement_verdict_candidate(record)
    rows = None
    omitted = None
    if (
        binding is not None
        and block is not None
        and type(block.get("candidate_index")) is int
        and (block["candidate_index"], block.get("candidate_sha256")) == binding
    ):
        if block.get("available") is True:
            rows = _verifier_rows(block.get("rows"))
        elif block.get("available") is False and block.get("omitted") in (
            "rows_limit",
            "record_limit",
        ):
            omitted = block["omitted"]
    items, list_omitted = _merged_requirements(held, rows)
    summary = _bounded(
        {
            "ledger_sha256": record.get("ledger_sha256"),
            "planner": _mapping(record.get("planner")),
            "mandatory_total": selected.get("mandatory_total"),
            "mandatory_satisfied": selected.get("mandatory_satisfied"),
            "unverifiable_count": selected.get("unverifiable_count"),
            "violated_count": selected.get("violated_count"),
        }
    )
    return {
        **(summary or {}),
        "list": items,
        "list_omitted": list_omitted or held_omitted,
        "planner_list_available": held is not None and list_omitted is None,
        "verdicts": {
            "available": rows is not None and list_omitted is None,
            "omitted": list_omitted or omitted,
            "candidate_index": None if binding is None else binding[0],
            "candidate_sha256": None if binding is None else binding[1],
            "new_issues": None
            if rows is None or block is None
            else _bounded(block.get("new_issues")),
            "new_issues_omitted": None
            if rows is None or block is None
            else block.get("new_issues_omitted"),
        },
    }


def _edit_reference_plan(value: object) -> Any:
    """Display the input-image edit's admitted roster, which is only a send plan."""

    plan = _mapping(value)
    if plan is None:
        return None
    bounded = _bounded(plan)
    if bounded is not plan:
        return bounded
    rows = plan.get("sent")
    # The edit pipeline refuses any dropped row before recording this plan. It does not
    # write a transmission flag here, even when the editor later receives the images.
    if (
        not isinstance(rows, list)
        or not rows
        or plan.get("dropped") != []
        or "transmitted" in plan
        or any(
            not isinstance(row, Mapping)
            or type(row.get("roster_index")) is not int
            or type(row.get("downscaled")) is not bool
            for row in rows
        )
    ):
        return None
    try:
        route_id = _REGISTRY_ID.validate_python(plan.get("route_id"), strict=True)
        asset_ids = [
            _REGISTRY_ID.validate_python(row.get("reference_asset_id"), strict=True) for row in rows
        ]
    except ValidationError:
        return None
    if len(set(asset_ids)) != len(asset_ids):
        return None
    # Reuse the send-record structure/digest check. The route is separate from that digest
    # and the checker excludes the transmission flag, which is false for this check only.
    document = dict(plan)
    del document["route_id"]
    document["transmitted"] = False
    if reference_send_problem(document, asset_ids) is not None:
        return None
    return {
        "route_id": route_id,
        "sha256": document["sha256"],
        "planned": [
            {
                "reference_asset_id": asset_id,
                "roster_index": row["roster_index"],
                "original_sha256": row["original_sha256"],
                "planned_sha256": row["sent_sha256"],
                "planned_width": row["sent_width"],
                "planned_height": row["sent_height"],
                "downscaled": row["downscaled"],
            }
            for asset_id, row in zip(asset_ids, rows, strict=True)
        ],
    }


def _edit_reference_dispatch(correction: Mapping[str, Any] | None) -> dict[str, Any]:
    """Only the correction child's receipt supplies observed editor dispatch counts."""

    correction = correction or {}
    details = {
        "available": False,
        "correction_status": clean_token(correction.get("status")),
        "correction_reason": clean_token(correction.get("reason")),
    }
    payload = _mapping(correction.get("reference_payload"))
    if payload is None or "dispatch_evidence" in payload or "legacy_dispatches" in payload:
        return details
    counts = (
        payload.get("sent"),
        payload.get("user_sent"),
        payload.get("wire_sent"),
        payload.get("dispatches"),
    )
    if any(type(count) is not int or count < 0 for count in counts):
        return details
    automatic, user, wire, dispatches = cast(tuple[int, int, int, int], counts)
    if wire != automatic + user or (wire > 0 and dispatches == 0):
        return details
    return {
        **details,
        "available": True,
        "automatic_sent": automatic,
        "user_sent": user,
        "wire_sent": wire,
        "dispatches": dispatches,
    }


def generation_details(
    job: object, timing: object, terminal: object, prompt_text: Mapping[str, Any] | None = None
) -> dict[str, Any] | None:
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
    drop_codes = None if row is None else row.get("reference_drop_codes")
    if isinstance(drop_codes, list) and drop_codes:
        # Audit row 27: the row's derived drop codes, shown beside the trim they come from.
        references["drop_codes"] = _bounded(drop_codes)
    retrieval = _mapping(record.get("retrieval"))
    if retrieval is not None and (stages := _mapping(retrieval.get("stages"))) is not None:
        references["stages"] = stages
    correction = _mapping(record.get("correction"))
    if "edit_reference_send" in record or (
        correction is not None and "reference_payload" in correction
    ):
        references["edit_plan"] = _edit_reference_plan(record.get("edit_reference_send"))
        references["edit_dispatch"] = _edit_reference_dispatch(correction)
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
        "requirements": _requirements(
            record,
            selected,
            None if prompt_text is None else prompt_text.get("requirements"),
            None if prompt_text is None else prompt_text.get("requirements_omitted"),
        ),
        "preservation": None,
        # What the restore step did to the delivered edit, as the correction half recorded it.
        "keep_unchanged": _bounded(
            None if correction is None else _mapping(correction.get("keep_unchanged"))
        ),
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
