"""R-195: no user quantity meets a product cap; only the named reply bounds can refuse one.

The count comes from the reply's cross-checked reading (``CountReading``); the English count
grammar these tests once enumerated is gone (decisions 576, 591), and readings in any language
are covered by ``test_fix282_count_reading``. Invariant (decision 130, fail-closed allowlist),
a Hypothesis property on the default derandomized ``ci`` profile: the only refusals of a read
count are feasibility checks or the named protocol bounds, and an accepted plan is exact.

The pre-mortem classes of ``tasks/archive/closed-20261231/R3_QUANTITY_CAPS_PREMORTEM_GEMINI.md``
still tracked here: class 5 resource exhaustion, 6 protocol and evidence integrity, 7 false-pass
paths.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.observation_audit import (
    MAX_ADDED_INSTANCES,
    MAX_EXISTING_INSTANCES,
    MAX_REPLY_BOXES,
    PlacementCode,
    parse_placement_reply,
    placement_groups,
    placement_schema,
)
from tests.unit.test_missing_object_placement import (
    ABSENT,
    LIMITS,
    MISSING,
    SAT,
    add,
    approved,
    cat_case,
    count_case,
    count_ledger,
    count_reply,
    decide,
    make_ledger,
    verdicts,
)


# Class 5 and the reply bounds: a count is planned under feasibility only; the reply
# protocol alone names its own limit.
def cups_prompt(n: int) -> tuple[str, str]:
    return f"a intact table, {n} cups on the table", f"{n} cups"


def total_reply(n: int, **changes: Any) -> dict[str, Any]:
    return count_reply(count_value=n, count_span=f"{n} cups", **changes)


def grid(count: int, *, x0: int, y0: int, size: int = 80, columns: int = 7) -> list[list[int]]:
    """Row-major footprints of one size that never overlap each other."""

    boxes = []
    for index in range(count):
        row, column = divmod(index, columns)
        left, top = x0 + column * (size + 5), y0 + row * (size + 5)
        boxes.append([left, top, left + size, top + size])
    return boxes


def new_boxes(count: int) -> list[list[int]]:
    return grid(count, x0=330, y0=480)


def small_grid(count: int) -> list[list[int]]:
    return grid(count, x0=0, y0=0, size=20, columns=20)


def group_plan(ledger: Any, verdict_tuple: Any, proposals: Any) -> Any:
    return placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    )


@given(st.integers(1, COUNT_VALUE_MAX))
def test_a_read_count_is_only_ever_refused_by_a_named_bound(n: int) -> None:
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    outcome = decide(ledger, verdict_tuple, proposals, total_reply(n, new_boxes=new_boxes(1)))
    codes = outcome.review_reason_codes()
    if n == 2:
        assert codes == ()
    elif n - 1 > MAX_ADDED_INSTANCES:
        assert codes == (PlacementCode.REPLY_BOUNDS.value,)
        assert outcome.detail_for(1) == (
            f"{n - 1} to add; one reply carries at most {MAX_ADDED_INSTANCES} new boxes"
        )
    else:
        # Too few boxes for the total (or nothing missing at n = 1) is an inconsistent
        # reply, never a cap: the reading, the total and the bounds are fine for this n.
        assert codes == (PlacementCode.COUNT_INCONSISTENT.value,)


@pytest.mark.parametrize("n", [3, 5, 12, 25])
def test_a_larger_count_is_planned_when_the_reply_shows_room_for_every_object(n: int) -> None:
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = total_reply(n, new_boxes=new_boxes(n - 1))
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == ()
    (decision,) = outcome.accepted()
    assert len(decision.new_boxes) == n - 1


def test_the_hundred_and_thirty_cups_request_names_the_reply_bound() -> None:
    span = "a hundred and thirty cups"
    prompt = f"a intact table, {span} on the table"
    ledger = make_ledger(
        prompt,
        [("entity", "a intact table"), ("count", span), ("relation", "cups on the table")],
        max_excerpt_units=6,
        relations={2: ("on", 0)},
    )
    ledger, verdict_tuple, proposals = count_case(ledger)
    reply = count_reply(
        count_form="unquantified",
        count_value=130,
        count_span=span,
        existing_boxes=[],
        visible_count=0,
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "130 to add; one reply carries at most 64 new boxes"


def test_the_largest_count_a_reply_can_carry_is_planned() -> None:
    n = MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    visible = grid(MAX_EXISTING_INSTANCES, x0=0, y0=0, size=50, columns=8)
    reply = total_reply(
        n,
        existing_boxes=visible,
        visible_count=len(visible),
        new_boxes=grid(MAX_ADDED_INSTANCES, x0=0, y0=520, size=50, columns=8),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert PlacementCode.REPLY_BOUNDS.value not in outcome.review_reason_codes()
    assert outcome.review_reason_codes() == ()


def tiny_boxes(count: int) -> list[list[int]]:
    """Parse-only boxes: the parser bounds the list length, not the geometry."""

    return [[0, 0, 1, 1]] * count


def stacked(count: int, *, y0: int) -> list[list[int]]:
    """Non-overlapping 50-unit footprints; 64 of them fill 400 rows, 36 more fit below y0=520."""

    return grid(count, x0=0, y0=y0, size=50, columns=8)


# F1: ``visible_count`` is an observation, so the schema states it up to the parser bound and
# a count the reply cannot list box by box is a named refusal, never a clamp.
def test_the_reply_schema_states_every_visible_count_the_parser_reads() -> None:
    ledger, verdict_tuple, proposals = count_case()
    group = group_plan(ledger, verdict_tuple, proposals).groups[0]
    properties = placement_schema(ledger, group, LIMITS)["properties"]
    assert properties["visible_count"]["maximum"] == COUNT_VALUE_MAX
    assert properties["existing_boxes"]["maxItems"] == MAX_EXISTING_INSTANCES
    assert properties["new_boxes"]["maxItems"] == MAX_ADDED_INSTANCES
    # The parser reads up to the bound so that an over-long list gets a named refusal.
    for field in ("existing_boxes", "new_boxes"):
        parse_placement_reply(
            ledger, group, LIMITS, count_reply(**{field: tiny_boxes(COUNT_VALUE_MAX)})
        )
        with pytest.raises(ValidationError):
            parse_placement_reply(
                ledger, group, LIMITS, count_reply(**{field: tiny_boxes(COUNT_VALUE_MAX + 1)})
            )
    parse_placement_reply(ledger, group, LIMITS, count_reply(visible_count=COUNT_VALUE_MAX))
    with pytest.raises(ValidationError):
        parse_placement_reply(ledger, group, LIMITS, count_reply(visible_count=COUNT_VALUE_MAX + 1))


@pytest.mark.parametrize("listed", [MAX_EXISTING_INSTANCES, 70])
def test_a_hundred_cups_with_seventy_visible_names_the_reply_bound(listed: int) -> None:
    # A decoder held to 64 boxes states the real count of 70; one that lists all 70 breaks the
    # box bound. Neither may add the 30 (or 36) objects that the clamped count implies.
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = total_reply(
        100,
        existing_boxes=stacked(listed, y0=0),
        visible_count=70,
        new_boxes=stacked(30, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.accepted() == ()
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "visible_count 70; one reply lists at most 64 existing boxes"


def test_sixty_five_visible_and_listed_cups_is_one_past_the_reply_bound() -> None:
    # Boundary of the box bound: 65 listed and stated is refused, though 65 + 35 = 100.
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = total_reply(
        100,
        existing_boxes=stacked(MAX_EXISTING_INSTANCES + 1, y0=0),
        visible_count=MAX_EXISTING_INSTANCES + 1,
        new_boxes=stacked(35, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.accepted() == ()
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)


def test_an_honest_sixty_four_visible_cups_still_add_the_rest() -> None:
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = total_reply(
        100,
        existing_boxes=stacked(64, y0=0),
        visible_count=64,
        new_boxes=stacked(36, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == ()
    (decision,) = outcome.accepted()
    assert len(decision.new_boxes) == 36


def test_more_listed_boxes_than_the_reply_bound_is_named_whatever_the_count() -> None:
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = total_reply(
        100,
        existing_boxes=stacked(70, y0=0),
        visible_count=MAX_EXISTING_INSTANCES,
        new_boxes=stacked(36, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "existing_boxes 70; one reply lists at most 64 existing boxes"


def test_more_new_boxes_than_the_reply_bound_is_named_even_when_few_are_missing() -> None:
    ledger, verdict_tuple, proposals = count_case()
    reply = count_reply(new_boxes=small_grid(MAX_ADDED_INSTANCES + 1))
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "new_boxes 65; one reply carries at most 64 new boxes"


@settings(deadline=None, max_examples=80)
@given(
    st.integers(2, MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES),
    st.integers(0, COUNT_VALUE_MAX),
    st.integers(0, MAX_ADDED_INSTANCES),
)
def test_for_any_total_and_visible_count_the_outcome_is_exact_or_a_named_refusal(
    n: int, visible: int, added: int
) -> None:
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    # A schema-bound decoder lists at most the protocol boxes whatever the true count is.
    reply = total_reply(
        n,
        existing_boxes=stacked(min(visible, MAX_EXISTING_INSTANCES), y0=0),
        visible_count=visible,
        new_boxes=stacked(added, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    codes = outcome.review_reason_codes()
    accepted = outcome.accepted()
    if accepted:
        # Exact: the objects already visible plus the added ones are the requested total.
        (decision,) = accepted
        assert codes == ()
        assert visible <= MAX_EXISTING_INSTANCES
        assert visible + len(decision.new_boxes) == n
        return
    assert len(codes) == 1
    if visible > MAX_EXISTING_INSTANCES or n - visible > MAX_ADDED_INSTANCES:
        assert codes == (PlacementCode.REPLY_BOUNDS.value,)


# F4: the ordinal room is the 64 listed boxes plus the one object the ordinal adds.
ORDINAL_LIMITS = replace(LIMITS, ordinal_requests=True)


def ordinal_outcome(span: str, n: int, visible: int) -> Any:
    ledger = make_ledger(span, [("entity", span)], max_excerpt_units=8)
    reply = {
        "object": "hat",
        "count_form": "ordinal",
        "count_value": n,
        "count_span": span,
        "existing_boxes": stacked(min(visible, MAX_EXISTING_INSTANCES), y0=0),
        "visible_count": visible,
        "scene_objects": [],
        "new_boxes": [[800, 800, 880, 880]],
        "status": "proposed",
    }
    return decide(ledger, verdicts(MISSING), {0: add("hat")}, reply, ORDINAL_LIMITS)


@pytest.mark.parametrize(
    ("span", "n"),
    [
        ("a sixty-sixth hat", 66),
        ("a 66th hat", 66),
        ("a hundred and first hat", 101),
        ("a 999th hat", 999),
    ],
)
def test_an_ordinal_above_the_reply_room_names_the_bound(span: str, n: int) -> None:
    outcome = ordinal_outcome(span, n, n - 1)
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(0) == (
        f"visible_count {n - 1}; one reply lists at most 64 existing boxes"
    )


def test_the_largest_ordinal_a_reply_can_carry_is_planned() -> None:
    n = MAX_EXISTING_INSTANCES + 1
    (decision,) = ordinal_outcome(f"a {n}th hat", n, n - 1).accepted()
    assert len(decision.new_boxes) == 1


@pytest.mark.parametrize(
    ("span", "model_value"), [("a 1000th hat", 1000), ("a 99999th hat", 99999)]
)
def test_a_model_ordinal_above_the_parser_bound_is_refused_at_the_wire(
    span: str, model_value: int
) -> None:
    with pytest.raises(ValidationError) as caught:
        ordinal_outcome(span, model_value, 0)
    error = caught.value.errors(include_input=False)[0]
    assert error["loc"] == ("count_value",) and error["type"] == "less_than_equal"
    assert error["ctx"]["le"] == COUNT_VALUE_MAX


@pytest.mark.parametrize("span", ["a 1000th hat", "東京15 hat"])
def test_prompt_digits_cannot_override_a_bound_model_ordinal(span: str) -> None:
    (decision,) = ordinal_outcome(span, 1, 0).accepted()
    assert len(decision.new_boxes) == 1


def test_the_protocol_bounds_are_named_constants_not_configuration() -> None:
    assert MAX_REPLY_BOXES == 64
    assert MAX_ADDED_INSTANCES == MAX_EXISTING_INSTANCES == MAX_REPLY_BOXES
    assert COUNT_VALUE_MAX == 999


# A10 and A15: the capability and feasibility refusals carry their numbers.
def test_two_object_kinds_are_refused_naming_the_capability_limit() -> None:
    ledger, _, proposals = cat_case()
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT),
        proposals={**proposals, 0: add("bench")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.LIMIT_EXCEEDED}
    assert set(plan.details.values()) == {"2 object kinds requested; at most 1 per audit"}


def test_a_feasibility_refusal_names_how_many_footprints_pass_the_check() -> None:
    prompt, count = cups_prompt(3)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    wide = [[500, 480, 600, 580], [0, 0, 1000, 1000]]
    outcome = decide(ledger, verdict_tuple, proposals, total_reply(3, new_boxes=wide))
    assert outcome.review_reason_codes() == (PlacementCode.SIZE_OUT_OF_BOUNDS.value,)
    assert outcome.detail_for(1) == "2 requested, 1 pass the footprint-size check"
