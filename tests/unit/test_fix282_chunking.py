"""D4 (decision 282, F3): an automatic kind adds more than one reply's boxes by chunks.

Every placement reply here is a labelled CPU double of the placement VLM; nothing here is
live VLM, SAM or editor evidence.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.observation_audit import (
    MAX_ADDED_INSTANCES,
    MAX_CHUNKS_PER_KIND,
    MAX_PLACEMENT_CALLS,
    MAX_PLAN_KINDS,
    PlacementAnchor,
    PlacementCode,
    PlacementSession,
    render_placement_call,
)
from tests.unit import test_missing_object_placement as c2
from tests.unit.test_fix282_count_reading import READING, plan_for, reading_reply

# A 9 x 8 grid of disjoint 100 x 100 boxes on the 0..1000 wire scale.
GRID = [
    [10 + (i % 9) * 110, 10 + (i // 9) * 110, 110 + (i % 9) * 110, 110 + (i // 9) * 110]
    for i in range(72)
]


def _session(count: int, *, negation: bool = False) -> tuple[str, Any, Any, PlacementSession]:
    items = [("entity", f"add {count} cups")]
    if negation:
        items.append(("negative", "no spoons"))
    prompt, ledger, plan = plan_for(items, "cups")
    return (
        prompt,
        ledger,
        plan,
        PlacementSession(ledger=ledger, plan=plan, limits=READING, original_prompt=prompt),
    )


def _reply(count: int, boxes: list[list[int]], **changes: Any) -> dict[str, Any]:
    reply = reading_reply("delta", count, f"{count} cups", target="cups", new=0)
    return reply | {"new_boxes": boxes} | changes


def _run(session: PlacementSession, replies: list[dict[str, Any]]) -> int:
    calls = 0
    for payload in replies:
        call = session.next_call()
        assert call is not None
        session.record(call, session.parse(call, payload))
        calls += 1
    return calls


def test_a_count_above_one_reply_is_placed_by_chunks_and_merged_in_order() -> None:
    count = MAX_ADDED_INSTANCES + 6
    _, _, _, session = _session(count)
    first = session.next_call()
    assert first is not None and first.already_placed is None
    session.record(first, session.parse(first, _reply(count, GRID[:MAX_ADDED_INSTANCES])))
    chunk = session.next_call()
    assert chunk is not None and chunk.already_placed == MAX_ADDED_INSTANCES
    assert session.expected_chunk(chunk) == 6
    # Every box chosen so far travels as reserved so the chunk cannot reuse a place.
    assert len(chunk.reserved_boxes) == MAX_ADDED_INSTANCES
    session.record(chunk, session.parse(chunk, _reply(count, GRID[MAX_ADDED_INSTANCES:count])))
    assert session.next_call() is None and session.calls == 2
    (decision,) = session.outcome().accepted()
    scale = 1000
    assert [[round(v * scale) for v in box] for box in decision.new_boxes] == GRID[:count]


def test_the_chunk_call_tells_the_vlm_what_was_placed() -> None:
    count = MAX_ADDED_INSTANCES + 1
    prompt, ledger, _, session = _session(count)
    _run(session, [_reply(count, GRID[:MAX_ADDED_INSTANCES])])
    chunk = session.next_call()
    assert chunk is not None
    rendered, _ = render_placement_call(
        ledger=ledger,
        verdicts=c2.verdicts(c2.MISSING),
        proposals={0: c2.add("cups")},
        call=chunk,
        limits=READING,
        original_prompt=prompt,
        source=c2._manifest(),
    )
    payload = json.loads(rendered.user_text)
    assert payload["already_placed"] == MAX_ADDED_INSTANCES
    assert payload["reserved_boxes"] == GRID[:MAX_ADDED_INSTANCES]
    assert payload["max_new_objects"] == MAX_ADDED_INSTANCES


@pytest.mark.parametrize(
    ("changes", "boxes", "code"),
    [
        # A chunk that changes the reading or the visible count, or carries the wrong number
        # of boxes, is inconsistent: the merge never mixes two readings.
        ({"count_value": 71, "count_span": "71 cups"}, 6, PlacementCode.COUNT_INCONSISTENT),
        (
            {"visible_count": 1, "existing_boxes": [[0, 900, 50, 950]]},
            6,
            PlacementCode.COUNT_INCONSISTENT,
        ),
        ({}, 5, PlacementCode.COUNT_INCONSISTENT),
        ({}, 7, PlacementCode.COUNT_INCONSISTENT),
        ({"status": "unresolved"}, 6, PlacementCode.UNRESOLVED),
        # The merged boxes are validated together: a chunk box over a first-call box fails.
        ({}, -1, PlacementCode.OCCLUSION_EXCEEDED),
    ],
)
def test_a_bad_chunk_refuses_the_kind(
    changes: dict[str, Any], boxes: int, code: PlacementCode
) -> None:
    count = MAX_ADDED_INSTANCES + 6
    _, _, _, session = _session(count)
    _run(session, [_reply(count, GRID[:MAX_ADDED_INSTANCES])])
    chunk_boxes = GRID[:6] if boxes == -1 else GRID[MAX_ADDED_INSTANCES:][:boxes]
    if boxes == 7:
        chunk_boxes = [*GRID[MAX_ADDED_INSTANCES:count], GRID[71]]
    call = session.next_call()
    assert call is not None
    session.record(call, session.parse(call, _reply(count, chunk_boxes, **changes)))
    assert session.next_call() is None
    (decision,) = session.outcome().decisions
    assert decision.code is code


@pytest.mark.parametrize(
    ("conflict", "code"), [("n0", PlacementCode.CONFLICTS_WITH_NEGATION), ("none", None)]
)
def test_a_chunk_that_reports_a_negation_conflict_refuses_the_kind(
    conflict: str, code: PlacementCode | None
) -> None:
    # RR5: the merge validates the first reply only, so a chunk's own conflict must count.
    count = MAX_ADDED_INSTANCES + 6
    _, _, plan, session = _session(count, negation=True)
    assert plan.groups[0].forbidden_indices
    first = _reply(count, GRID[:MAX_ADDED_INSTANCES], forbidden_conflict="none")
    chunk = _reply(count, GRID[MAX_ADDED_INSTANCES:count], forbidden_conflict=conflict)
    _run(session, [first, chunk])
    assert session.next_call() is None
    (decision,) = session.outcome().decisions
    assert decision.code is code


@pytest.mark.parametrize(
    "changes",
    [
        {"anchor_keep_index": 0},
        {"anchor": PlacementAnchor(name="table", relation="on", box=(0.1, 0.1, 0.5, 0.5))},
    ],
)
def test_a_chunk_that_changes_its_host_is_inconsistent(changes: dict[str, Any]) -> None:
    # RR5: the merged check keeps the first call's anchor, so a chunk naming another host
    # (a labelled field edit of a parsed reply; this fixture has no relation) is refused.
    count = MAX_ADDED_INSTANCES + 6
    _, _, _, session = _session(count)
    _run(session, [_reply(count, GRID[:MAX_ADDED_INSTANCES])])
    call = session.next_call()
    assert call is not None
    (parsed,) = session.parse(call, _reply(count, GRID[MAX_ADDED_INSTANCES:count]))
    session.record(call, (replace(parsed, **changes),))
    (decision,) = session.outcome().decisions
    assert decision.code is PlacementCode.COUNT_INCONSISTENT


def test_a_first_reply_with_fewer_boxes_than_one_chunk_is_refused() -> None:
    count = MAX_ADDED_INSTANCES + 6
    _, _, _, session = _session(count)
    _run(session, [_reply(count, GRID[: count - 10])])
    assert session.next_call() is None
    (decision,) = session.outcome().decisions
    assert decision.code is PlacementCode.COUNT_INCONSISTENT
    assert f"must carry {MAX_ADDED_INSTANCES}" in decision.detail


def test_a_cited_count_above_the_parser_bound_is_refused_by_name() -> None:
    prompt, ledger, plan = plan_for([("entity", "add 1000 cups")], "cups")
    session = PlacementSession(ledger=ledger, plan=plan, limits=READING, original_prompt=prompt)
    # The bound is on the model's cited value (``count_above_bound``). ``cbebd5be`` / decisions
    # 630-631 stopped reading the span's numerals, so the value itself must exceed it: the wire
    # parse refuses it first (next test); a reply that reaches ``record`` with such a value is
    # refused by name here.
    reply = reading_reply("delta", COUNT_VALUE_MAX, "1000 cups", target="cups", new=1)
    call = session.next_call()
    assert call is not None
    (parsed,) = session.parse(call, reply)
    above = replace(parsed, reading=replace(parsed.reading, value=COUNT_VALUE_MAX + 1))
    session.record(call, (above,))
    (decision,) = session.outcome().decisions
    assert decision.code is PlacementCode.REPLY_BOUNDS
    assert str(COUNT_VALUE_MAX) in decision.detail


def test_the_wire_parse_refuses_a_cited_count_above_the_parser_bound() -> None:
    prompt, ledger, plan = plan_for([("entity", "add 1000 cups")], "cups")
    session = PlacementSession(ledger=ledger, plan=plan, limits=READING, original_prompt=prompt)
    call = session.next_call()
    assert call is not None
    reply = reading_reply("delta", COUNT_VALUE_MAX + 1, "1000 cups", target="cups", new=1)
    with pytest.raises(ValidationError, match="less than or equal to 999"):
        session.parse(call, reply)


def test_a_cited_count_at_the_parser_bound_is_checked_against_the_boxes() -> None:
    # Same prompt and span, value 999: inside the bound, so it is not a bound refusal; the box
    # count decides (1 box for 999 is inconsistent), the job ends in a named refusal.
    prompt, ledger, plan = plan_for([("entity", "add 1000 cups")], "cups")
    session = PlacementSession(ledger=ledger, plan=plan, limits=READING, original_prompt=prompt)
    reply = reading_reply("delta", COUNT_VALUE_MAX, "1000 cups", target="cups", new=1)
    _run(session, [reply])
    (decision,) = session.outcome().decisions
    assert decision.code is PlacementCode.COUNT_INCONSISTENT


def test_the_call_bounds_follow_from_the_parser_and_reply_bounds() -> None:
    assert MAX_CHUNKS_PER_KIND * MAX_ADDED_INSTANCES >= COUNT_VALUE_MAX
    assert (MAX_CHUNKS_PER_KIND - 1) * MAX_ADDED_INSTANCES < COUNT_VALUE_MAX
    assert MAX_PLACEMENT_CALLS == MAX_PLAN_KINDS * MAX_CHUNKS_PER_KIND


# 20 x 20 disjoint 48 x 48 boxes (area 0.0023 of the image) for the schedule property.
SMALL = [
    [(i % 20) * 50, (i // 20) * 50, (i % 20) * 50 + 48, (i // 20) * 50 + 48] for i in range(400)
]


# Property: whatever the count, well-formed chunks make exactly ceil(count / 64) calls,
# each asked for the next boxes, and the merge keeps every box in chunk order.
@settings(max_examples=25, deadline=None)
@given(count=st.integers(1, len(SMALL)))
def test_the_chunk_schedule_is_deterministic_property(count: int) -> None:
    _, _, _, session = _session(count)
    placed = 0
    while (call := session.next_call()) is not None:
        assert (call.already_placed or 0) == placed
        take = (
            min(MAX_ADDED_INSTANCES, count)
            if call.already_placed is None
            else session.expected_chunk(call)
        )
        session.record(call, session.parse(call, _reply(count, SMALL[placed : placed + take])))
        placed += take
    assert session.calls == -(-count // MAX_ADDED_INSTANCES) and placed == count
    (decision,) = session.outcome().accepted()
    assert [[round(v * 1000) for v in box] for box in decision.new_boxes] == SMALL[:count]
