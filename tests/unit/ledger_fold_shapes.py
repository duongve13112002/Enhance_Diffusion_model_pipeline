"""Labelled current model declarations derived from historical fold fixtures (R-261).

``EDIT10`` and ``EDIT9`` retain the rows of saved Haiku 5.5 replies (V21, no flag on an
event) of the demo-2 runs
``smoke517-edit10-edit-vn-02`` and ``smoke517-edit9-edit-vn-02``, rebuilt from their stored
attempt detail (kind, offsets, change kind, flag, bindings) over the verbatim prompt. The other
shapes are labelled generated stand-ins, never live planner evidence. ``payload`` adds
explicit V27 atomic/completeness declarations as a double; it does not relabel the
saved replies or their old digests as current model evidence.
"""

from __future__ import annotations

from typing import Any

from image_correction.fold_order_types import OrderCheckVerdicts
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    OrderCheckEvidence,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from tests.support.model_ledger_fixtures import declare_all_visual_carriers
from tests.support.planner_payload import current_planner_reply

EDIT_PROMPT = "Đổi bát mì trên bàn thành một bát phở bò."

# (kind, start, end, change_kind, requested_edit, depends_on) in reply order.
Row = tuple[str, int, int, str, bool, tuple[int, ...] | None]

EDIT10: tuple[Row, ...] = (
    ("entity", 4, 10, "object_replace", False, None),
    ("negative", 0, 10, "object_replace", True, (0,)),
    ("entity", 16, 19, "layout", False, None),
    ("relation", 11, 19, "layout", False, (0, 2)),
    ("entity", 26, 40, "object_add", False, None),
    ("count", 26, 29, "count", False, (4,)),
    ("event", 20, 25, "object_replace", False, (0, 4)),
)
EDIT9: tuple[Row, ...] = (
    ("entity", 4, 10, "object_replace", False, None),
    ("entity", 16, 19, "layout", False, None),
    ("relation", 11, 15, "layout", False, (0, 1)),
    ("event", 0, 3, "object_replace", False, (0,)),
    ("negative", 4, 10, "object_replace", True, None),
    ("entity", 30, 40, "object_add", False, None),
    ("count", 26, 29, "count", False, (5,)),
    ("event", 20, 25, "object_replace", False, (5,)),
)


def flag_events(rows: tuple[Row, ...]) -> tuple[Row, ...]:
    """SIMULATED V22 flags (decision 561): every event row of a saved V21 reply carries the flag.

    The saved replies predate the flag, so the live Haiku/Qwen behaviour under V22 is not_run;
    these variants only prove what the ledger does once the planner sets it.
    """

    return tuple(
        (kind, start, end, change, flagged or kind == "event", deps)
        for kind, start, end, change, flagged, deps in rows
    )


EDIT10_V22: tuple[Row, ...] = flag_events(EDIT10)
EDIT9_V22: tuple[Row, ...] = flag_events(EDIT9)
# SIMULATED (decision 562): the V22 prompt tells the planner to flag the order's own verb as an
# event beside the flagged negative ("change X into Y" = flagged negative X, flagged event
# "change"); the saved edit10 reply has no event for "Đổi", so it is added here. Not stored
# model output; the re-span of the negative needs it (every other word must be a flagged command).
EDIT10_V22_VERB: tuple[Row, ...] = (
    *EDIT10_V22,
    ("event", 0, 3, "object_replace", True, (0,)),
)

# Current doubles attach the retained placement to the incoming bowl and the table.
EDIT10_V4 = tuple(
    (*row[:5], (2, 4)) if index == 3 else row for index, row in enumerate(EDIT10_V22_VERB)
)
EDIT9_V4 = tuple(
    (*row[:5], (1, 5)) if index == 2 else (*row[:5], (0,)) if index == 4 else row
    for index, row in enumerate(EDIT9_V22)
)

# Labelled double of an admissible folded replacement with an independent keep row.
REPLACEMENT_PROMPT = "Đổi bát mì thành bát phở bò, giữ bàn."


def folded_replacement() -> RequirementLedger:
    rows = spans(
        REPLACEMENT_PROMPT,
        ("bát mì", "entity", "object_replace", None),
        ("bát phở bò", "entity", "object_add", None),
        ("Đổi bát mì", "negative", "object_replace", (0,)),
        ("bàn", "entity", "layout", None),
        ("Đổi", "event", "object_replace", (0,)),
        ("thành", "event", "object_replace", (0, 1)),
    )
    rows = (*rows[:2], *flag_events(rows[2:]))
    negative = rows[2]
    rows = (*rows[:2], (*negative[:4], True, negative[5]), *rows[3:])
    wire = payload(REPLACEMENT_PROMPT, rows, negative_targets={2: 0}).model_dump(mode="python")
    for index in (4, 5):
        wire["requirements"][index]["covered_by"] = (0, 1, 2)
    return ledger(
        REPLACEMENT_PROMPT,
        rows,
        edit_instruction=True,
        negative_targets={2: 0},
        payload=RequirementPlannerPayload.model_validate(wire),
    )


GENERATION_PROMPT = "A cat holding a red umbrella."


def spans(prompt: str, *rows: tuple[str, str, str, tuple[int, ...] | None]) -> tuple[Row, ...]:
    """Rows from ``(excerpt, kind, change_kind, depends_on)``; the first match places each."""

    return tuple(
        (kind, prompt.index(excerpt), prompt.index(excerpt) + len(excerpt), change, False, deps)
        for excerpt, kind, change, deps in rows
    )


GENERATION: tuple[Row, ...] = spans(
    GENERATION_PROMPT,
    ("A cat", "entity", "object_add", None),
    ("holding", "event", "object_add", (0, 2)),
    ("a red umbrella", "entity", "object_add", None),
    ("red", "attribute", "attribute", (2,)),
)


def envelope(prompt: str) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def payload(
    prompt: str,
    rows: tuple[Row, ...],
    *,
    negative_targets: dict[int, int | str] | None = None,
) -> RequirementPlannerPayload:
    items: list[dict[str, Any]] = []
    for kind, start, end, change_kind, flagged, depends_on in rows:
        item: dict[str, Any] = {
            "atomic": True,
            "segment": 0,
            "kind": kind,
            "excerpt": prompt[start:end],
            "change_kind": change_kind,
        }
        if flagged:
            item["requested_edit"] = True
        if depends_on is not None:
            item["depends_on"] = list(depends_on)
        elif kind not in {"entity", "global"}:
            item["depends_on"] = []
        if negative_targets is not None and len(items) in negative_targets:
            item["negative_target"] = negative_targets[len(items)]
        items.append(item)
    body = {
        "contract_version": "3",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": declare_all_visual_carriers(items),
    }
    return RequirementPlannerPayload.model_validate(
        body if negative_targets is None else current_planner_reply(body)
    )


def attempts_for(order_verdicts: OrderCheckVerdicts | None) -> tuple[PlannerAttemptEvidence, ...]:
    """The planner attempt a checked fold is bound to (a labelled stand-in, no provider call).

    A ledger refuses a fold that names a checker reply no attempt completed, so a test that builds
    a checked fold by hand carries the evidence the service would have recorded: one completed
    check holding the verdicts' reply digest. ``()`` when there is no reply to name.
    """

    if order_verdicts is None or order_verdicts.response_sha256 is None:
        return ()
    confirmed = sum(item.role == "order" for item in order_verdicts.verdicts.values())
    return (
        PlannerAttemptEvidence(
            provider_id="qwen-requirement-planner",
            model_id="test-double",
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.SUCCEEDED,
            response_sha256="a" * 64,
            order_check=OrderCheckEvidence(
                outcome="completed",
                candidates=max(1, len(order_verdicts.verdicts)),
                confirmed=confirmed,
                response_sha256=order_verdicts.response_sha256,
                elapsed_ms=0,
            ),
        ),
    )


def ledger(
    prompt: str,
    rows: tuple[Row, ...],
    *,
    edit_instruction: bool,
    negative_targets: dict[int, int | str] | None = None,
    **overrides: Any,
) -> RequirementLedger:
    arguments: dict[str, Any] = {
        "edit_instruction": edit_instruction,
        "original": envelope(prompt),
        "enhanced": None,
        "payload": payload(prompt, rows, negative_targets=negative_targets),
        "extraction_method": ExtractionMethod.LOCAL,
        "provider_id": "qwen-requirement-planner",
        "order_verdicts": None,
    }
    arguments.update(overrides)
    arguments.setdefault("attempts", attempts_for(arguments["order_verdicts"]))
    return ledger_from_planner_payload(**arguments)
