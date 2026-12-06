"""Existing model order-check call, declared coverage, wire IDs and failure evidence.

All providers are labelled scripted doubles. No object role, carrier or negative
scope is inferred from words, numeric spelling or source containment.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.fold_order_check import (
    MAX_ORDER_CANDIDATES,
    MAX_ORDER_ENTITIES,
    ORDER_CHECK_REVISION,
    MergedOrderCheck,
    OrderCheckReplyError,
    parse_order_verdicts,
    render_order_check,
    run_order_check,
    supports_order_check,
    unsupported_order_check,
)
from image_correction.fold_order_types import (
    ORDER_ROLES,
    OrderCheckVerdicts,
    OrderVerdict,
    Span,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.requirement_ledger import (
    CarrierRow,
    CoverageVerdict,
    ExtractionMethod,
    OrderCandidate,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    ledger_from_planner_payload,
    planner_order_candidates,
    repair_raises_edit_command,
)
from image_correction.requirement_planner import (
    PlannerAttemptKind,
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    bind_merged_plan,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.model_ledger_fixtures import declare_all_visual_carriers
from tests.support.planner_payload import current_planner_reply
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

# (excerpt or (excerpt, nth occurrence), kind, change_kind or None, flagged, depends_on)
Spec = tuple[str | tuple[str, int], str, str | None, bool, tuple[int, ...] | None]

SHA = "a" * 64
MAX_BYTES = 1_048_576
V01_TEXT_SHA256 = "07a108277abb91266a7a6982ae97169bafe0222bbe9c8fe7688560f78034e126"
V02_TEXT_SHA256 = "dc8c2cb01a6001ed538fe974a5cd50d0176ae01744b240ae5aacb692ed69585a"
V03_TEXT_SHA256 = "ebbe765cd59f617ba42b310093ab8be3cdd97adbae13131137e97c4cf1ae85e7"


def payload_for(
    prompt: str,
    specs: tuple[Spec, ...],
    carriers: dict[int, tuple[int, ...]] | None = None,
    *,
    negative_targets: dict[int, int | str] | None = None,
) -> RequirementPlannerPayload:
    envelope = shapes.envelope(prompt)
    segments = segment_prompt(envelope)
    items: list[dict[str, Any]] = []
    for index, (place, kind, change, flagged, deps) in enumerate(specs):
        excerpt, nth = (place, 0) if isinstance(place, str) else place
        start = -1
        for _ in range(nth + 1):
            start = prompt.index(excerpt, start + 1)
        segment = next(item.index for item in segments if item.start <= start < item.end)
        item: dict[str, Any] = {
            "segment": segment,
            "kind": kind,
            "excerpt": excerpt,
            "atomic": True,
        }
        if change is not None:
            item["change_kind"] = change
        if flagged:
            item["requested_edit"] = True
        if carriers is not None and index in carriers:
            item["covered_by"] = carriers[index]
        if deps is not None:
            item["depends_on"] = list(deps)
        elif kind not in {"entity", "global"}:
            item["depends_on"] = []
        if negative_targets is not None and index in negative_targets:
            item["negative_target"] = negative_targets[index]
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


def led(
    prompt: str,
    specs: tuple[Spec, ...],
    verdicts: OrderCheckVerdicts | None = None,
    *,
    edit: bool = True,
    carriers: dict[int, tuple[int, ...]] | None = None,
) -> RequirementLedger:
    return ledger_from_planner_payload(
        original=shapes.envelope(prompt),
        enhanced=None,
        payload=payload_for(prompt, specs, carriers),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=shapes.attempts_for(verdicts),
        edit_instruction=edit,
        order_verdicts=verdicts,
    )


def span_of(prompt: str, excerpt: str | tuple[str, int]) -> Span:
    text, nth = (excerpt, 0) if isinstance(excerpt, str) else excerpt
    start = -1
    for _ in range(nth + 1):
        start = prompt.index(text, start + 1)
    return (start, start + len(text))


def verdicts(
    prompt: str, *entries: tuple[str | tuple[str, int], str, tuple[str | tuple[str, int], ...]]
) -> OrderCheckVerdicts:
    """Verdicts from ``(event excerpt, role, taken entity excerpts)``; the reply hash is fixed."""

    return OrderCheckVerdicts(
        verdicts={
            span_of(prompt, event): OrderVerdict(
                role=role,  # type: ignore[arg-type]
                taken=tuple(span_of(prompt, item) for item in taken),
            )
            for event, role, taken in entries
        },
        response_sha256=SHA,
    )


def kept(ledger: RequirementLedger, kind: str, text: str) -> bool:
    return any(item.kind.value == kind and item.text == text for item in ledger.requirements)


def fragments(ledger: RequirementLedger) -> list[tuple[str, int, int]]:
    return [(item.reason, item.start, item.end) for item in ledger.folded_fragments]


# --- Shapes: removal with a carrier, depicted action, tagged/untagged replacements. -------------

HAT = "Remove the hat from the cat."
HAT_SPECS: tuple[Spec, ...] = (
    ("the hat", "entity", "object_remove", False, None),
    ("the cat", "entity", "layout", False, None),
    ("Remove", "event", "object_remove", True, (0, 1)),
    ("the hat", "negative", "object_remove", True, (0,)),
)
DOG = "Add a dog catching a ball"
DOG_SPECS: tuple[Spec, ...] = (
    ("a dog", "entity", "object_add", False, None),
    ("a ball", "entity", "object_add", False, None),
    ("catching", "event", "object_add", True, (0, 1)),
)
# T3: the replaced "the plate" is tagged layout; T5: left untagged. Both have no negative.
CUP = "Replace the cup and the plate with a vase."


def cup_specs(plate_change: str | None) -> tuple[Spec, ...]:
    return (
        ("the cup", "entity", "object_replace", False, None),
        ("the plate", "entity", plate_change, False, None),
        ("a vase", "entity", "object_add", False, None),
        ("Replace", "event", "object_replace", True, (0, 2)),
        ("the cup", "negative", "object_replace", True, (0,)),
    )


def test_the_flag_only_fold_is_the_baseline_and_a_confirming_check_matches_it() -> None:
    flag_only = led(HAT, HAT_SPECS)
    assert not kept(flag_only, "event", "Remove")
    checked = led(HAT, HAT_SPECS, verdicts(HAT, ("Remove", "order", ("the hat",))))
    assert fragments(checked) == fragments(flag_only) != []
    assert checked.folded_fragments[0].order_check_sha256 == SHA
    assert flag_only.folded_fragments[0].order_check_sha256 is None


TWO = "Remove the hat and the scarf."


def two_specs(with_scarf_negative: bool) -> tuple[Spec, ...]:
    base: tuple[Spec, ...] = (
        ("the hat", "entity", "object_remove", False, None),
        ("the scarf", "entity", "object_remove", False, None),
        ("Remove", "event", "object_remove", True, (0, 1)),
        ("the hat", "negative", "object_remove", True, (0,)),
    )
    if with_scarf_negative:
        return (*base, ("the scarf", "negative", "object_remove", True, (1,)))
    return base


ADD = "Add a hat to the cat."
ADD_SPECS: tuple[Spec, ...] = (
    ("a hat", "entity", "object_add", False, None),
    ("the cat", "entity", "layout", False, None),
    ("Add", "event", "object_add", True, (0, 1)),
)
CROSS = "Remove the hat.\nKeep the cat."
CROSS_SPECS: tuple[Spec, ...] = (
    ("the hat", "entity", "object_remove", False, None),
    ("the cat", "entity", "layout", False, None),
    ("Remove", "event", "object_remove", True, (0,)),
    ("the hat", "negative", "object_remove", True, (0,)),
)
# T3 and T5 together: one replaced entity tagged layout, one untagged, each needing its negative.
BOWL = "Replace the cup and the plate and the bowl with a vase."


def bowl_specs(*, carried: bool) -> tuple[Spec, ...]:
    base: tuple[Spec, ...] = (
        ("the cup", "entity", "object_replace", False, None),
        ("the plate", "entity", "layout", False, None),
        ("the bowl", "entity", None, False, None),
        ("a vase", "entity", "object_add", False, None),
        ("Replace", "event", "object_replace", True, (0, 3)),
        ("the cup", "negative", "object_replace", True, (0,)),
    )
    if not carried:
        return base
    return (
        *base,
        ("the plate", "negative", "object_replace", True, (1,)),
        ("the bowl", "negative", "object_replace", True, (2,)),
    )


# --- The 36 structural cases (G2): each row is a flag-only baseline and a scripted checker. ------

Build = Callable[[OrderCheckVerdicts | None], RequirementLedger]
EMPTY = OrderCheckVerdicts(verdicts={}, response_sha256=None)


def on(
    prompt: str,
    specs: tuple[Spec, ...],
    *,
    edit: bool = True,
    carriers: dict[int, tuple[int, ...]] | None = None,
) -> Build:
    return lambda check: led(prompt, specs, check, edit=edit, carriers=carriers)


def edit_shape(rows: tuple[shapes.Row, ...]) -> Build:
    return lambda check: shapes.ledger(
        shapes.EDIT_PROMPT, rows, edit_instruction=True, order_verdicts=check
    )


def one(prompt: str, event: str, role: str, *taken: str) -> OrderCheckVerdicts:
    return verdicts(prompt, (event, role, taken))


E = shapes.EDIT_PROMPT
EDIT_BOTH_ORDER = verdicts(E, ("Đổi", "order", ("bát mì",)), ("thành", "order", ("bát mì",)))
EDIT_BOTH_DEPICTION = verdicts(E, ("Đổi", "depiction", ()), ("thành", "depiction", ()))
EDIT8_ROWS: tuple[shapes.Row, ...] = (
    ("entity", 4, 10, "object_replace", False, None),
    ("entity", 26, 40, "object_add", False, None),
    ("event", 0, 3, "object_replace", True, (0, 1)),
)
NON_ENTITY = OrderCheckVerdicts(
    verdicts={span_of(HAT, "Remove"): OrderVerdict(role="order", taken=((0, 3),))},
    response_sha256=SHA,
)

# (id, build, check, expect): "fold" = the checked fold equals the flag-only fold (not empty);
# "keep" = the checked fold drops and re-spans nothing.
STRUCTURAL: tuple[tuple[str, Build, OrderCheckVerdicts, str], ...] = (
    ("hat-order-takes-hat", on(HAT, HAT_SPECS), one(HAT, "Remove", "order", "the hat"), "fold"),
    ("hat-order-takes-nothing", on(HAT, HAT_SPECS), one(HAT, "Remove", "order"), "fold"),
    (
        "hat-order-takes-cat",
        on(HAT, HAT_SPECS, carriers={2: (0, 3)}),
        one(HAT, "Remove", "order", "the cat"),
        "keep",
    ),
    ("hat-order-takes-no-entity", on(HAT, HAT_SPECS), NON_ENTITY, "keep"),
    ("hat-depiction", on(HAT, HAT_SPECS), one(HAT, "Remove", "depiction"), "keep"),
    ("hat-unsure", on(HAT, HAT_SPECS), one(HAT, "Remove", "unsure"), "keep"),
    (
        "hat-verdict-for-another-span",
        on(HAT, HAT_SPECS),
        one(HAT, "the cat", "order", "the hat"),
        "keep",
    ),
    ("hat-empty-map", on(HAT, HAT_SPECS), EMPTY, "keep"),
    ("b-f2-order", on(DOG, DOG_SPECS), one(DOG, "catching", "order"), "fold"),
    ("b-f2-depiction", on(DOG, DOG_SPECS), one(DOG, "catching", "depiction"), "keep"),
    ("b-f2-unsure", on(DOG, DOG_SPECS), one(DOG, "catching", "unsure"), "keep"),
    ("b-f2-empty-map", on(DOG, DOG_SPECS), EMPTY, "keep"),
    ("add-order", on(ADD, ADD_SPECS), one(ADD, "Add", "order"), "fold"),
    ("add-depiction", on(ADD, ADD_SPECS), one(ADD, "Add", "depiction"), "keep"),
    (
        "t3-order-takes-both",
        on(CUP, cup_specs("layout")),
        one(CUP, "Replace", "order", "the cup", "the plate"),
        "fold",
    ),
    (
        "t3-order-takes-cup",
        on(CUP, cup_specs("layout")),
        one(CUP, "Replace", "order", "the cup"),
        "fold",
    ),
    ("t3-unsure", on(CUP, cup_specs("layout")), one(CUP, "Replace", "unsure"), "keep"),
    (
        "t5-order-takes-both",
        on(CUP, cup_specs(None)),
        one(CUP, "Replace", "order", "the cup", "the plate"),
        "fold",
    ),
    (
        "t5-order-takes-cup",
        on(CUP, cup_specs(None)),
        one(CUP, "Replace", "order", "the cup"),
        "fold",
    ),
    ("t5-unsure", on(CUP, cup_specs(None)), one(CUP, "Replace", "unsure"), "keep"),
    (
        "t3-t5-uncarried",
        on(BOWL, bowl_specs(carried=False)),
        one(BOWL, "Replace", "order", "the cup", "the plate", "the bowl"),
        "fold",
    ),
    (
        "t3-t5-carried",
        on(BOWL, bowl_specs(carried=True)),
        one(BOWL, "Replace", "order", "the cup", "the plate", "the bowl"),
        "fold",
    ),
    (
        "two-removals-scarf-uncarried",
        on(TWO, two_specs(False)),
        one(TWO, "Remove", "order", "the hat", "the scarf"),
        "fold",
    ),
    (
        "two-removals-both-carried",
        on(TWO, two_specs(True)),
        one(TWO, "Remove", "order", "the hat", "the scarf"),
        "fold",
    ),
    (
        "two-removals-checker-reads-hat-only",
        on(TWO, two_specs(False)),
        one(TWO, "Remove", "order", "the hat"),
        "fold",
    ),
    (
        "two-removals-checker-reads-scarf-only",
        on(TWO, two_specs(False)),
        one(TWO, "Remove", "order", "the scarf"),
        "fold",
    ),
    (
        "cross-segment-taken-entity",
        on(CROSS, CROSS_SPECS, carriers={2: (0, 3)}),
        one(CROSS, "Remove", "order", "the cat"),
        "keep",
    ),
    (
        "cross-segment-own-entity",
        on(CROSS, CROSS_SPECS, carriers={2: (0, 3)}),
        one(CROSS, "Remove", "order", "the hat"),
        "fold",
    ),
    (
        "generation-job-flagged-negative-order",
        on(HAT, HAT_SPECS, edit=False),
        one(HAT, "Remove", "order", "the hat"),
        "keep",
    ),
    ("generation-job-flagged-negative-empty", on(HAT, HAT_SPECS, edit=False), EMPTY, "keep"),
    ("edit10-both-order", edit_shape(shapes.EDIT10_V22_VERB), EDIT_BOTH_ORDER, "fold"),
    ("edit10-both-depiction", edit_shape(shapes.EDIT10_V22_VERB), EDIT_BOTH_DEPICTION, "keep"),
    ("edit10-empty-map", edit_shape(shapes.EDIT10_V22_VERB), EMPTY, "keep"),
    ("edit9-both-order", edit_shape(shapes.EDIT9_V22), EDIT_BOTH_ORDER, "fold"),
    ("edit9-both-depiction", edit_shape(shapes.EDIT9_V22), EDIT_BOTH_DEPICTION, "keep"),
    ("edit8-event-only", edit_shape(EDIT8_ROWS), one(E, "Đổi", "order", "bát mì"), "fold"),
)


def test_the_structural_set_has_36_cases_with_unique_ids() -> None:
    assert len(STRUCTURAL) == 36 and len({row[0] for row in STRUCTURAL}) == 36


@pytest.mark.parametrize(
    ("build", "check", "expect"),
    [pytest.param(*row[1:], id=row[0]) for row in STRUCTURAL],
)
def test_structural_case(build: Build, check: OrderCheckVerdicts, expect: str) -> None:
    flag_only = build(None)
    checked = build(check)
    # Fail closed: a check can only remove a fold, never add one.
    assert set(fragments(checked)) <= set(fragments(flag_only))
    if expect == "fold":
        assert flag_only.folded_fragments and fragments(checked) == fragments(flag_only)
        assert all(f.order_check_sha256 == check.response_sha256 for f in checked.folded_fragments)
    else:
        assert checked.folded_fragments == ()


def test_the_generation_job_keeps_its_flagged_event_and_negative() -> None:
    ledger = led(HAT, HAT_SPECS, one(HAT, "Remove", "order", "the hat"), edit=False)
    assert kept(ledger, "event", "Remove") and kept(ledger, "negative", "the hat")


@pytest.mark.parametrize("foreign", ["attribute", "identical", "subspan", "sibling", "mixed"])
def test_taken_must_be_this_commands_exact_entity_carrier(foreign: str) -> None:
    prompt = "Take off the red hat; remove a scarf beside a hat."
    own = "the red hat"
    specs: tuple[Spec, ...] = (
        (own, "entity", "object_remove", False, None),
        ("red", "attribute", None, False, (0,)),
        (("hat", 0), "entity", None, False, None),
        ("scarf", "entity", "object_remove", False, None),
        ("Take off", "event", "object_remove", True, (0,)),
        ("remove", "event", "object_remove", True, (3,)),
        (own, "negative", "object_remove", True, (0,)),
        (("hat", 1), "entity", None, False, None),
    )
    carriers = {4: (2 if foreign == "identical" else 0, 1, 6), 5: (3,)}
    taken: dict[str, tuple[str | tuple[str, int], ...]] = {
        "attribute": ("red",),
        "identical": (("hat", 1),),
        "subspan": (("hat", 0),),
        "sibling": ("scarf",),
        "mixed": (own, "scarf"),
    }
    check = verdicts(prompt, ("Take off", "order", taken[foreign]))
    assert not kept(led(prompt, specs, carriers=carriers), "event", "Take off")
    checked = led(prompt, specs, check, carriers=carriers)
    assert kept(checked, "event", "Take off") and kept(checked, "negative", own)


@given(
    carriers=st.sets(st.integers(0, 2), min_size=1),
    taken=st.sets(st.integers(0, 2)),
    split=st.booleans(),
)
def test_taken_binding_is_exactly_the_command_carrier_subset(
    carriers: set[int], taken: set[int], split: bool
) -> None:
    entities = ("hat", "scarf", "collar")
    prompt = ("Remove.\n" if split else "Remove ") + ", ".join(entities)
    specs: tuple[Spec, ...] = (
        *((entity, "entity", "object_remove", False, None) for entity in entities),
        ("Remove", "event", "object_remove", True, tuple(sorted(carriers))),
        ("hat", "negative", "object_remove", True, (0,)),
    )
    graph = {3: (*sorted(carriers), 4)}
    baseline = led(prompt, specs, carriers=graph)
    assert not kept(baseline, "event", "Remove")
    ledger = led(
        prompt,
        specs,
        one(prompt, "Remove", "order", *(entities[i] for i in sorted(taken))),
        carriers=graph,
    )
    assert bool(ledger.folded_fragments) == (taken <= carriers)
    assert kept(ledger, "event", "Remove") == (not taken <= carriers)
    assert kept(ledger, "negative", "hat")


def test_the_replaced_entity_exemption_needs_the_edit_job_marker() -> None:
    # Open point 1: a generation job that carries a flagged negative exempts no entity.
    from image_correction.audit_plan import RequirementKind, RequirementStatus
    from image_correction.requirement_reconciliation import replaced_entity_ids

    rows = [
        (CarrierRow("e1", RequirementKind.ENTITY, 7, 14, (), False), RequirementStatus.SATISFIED),
        (
            CarrierRow("n1", RequirementKind.NEGATIVE, 7, 14, ("e1",), True, "e1"),
            RequirementStatus.VIOLATED,
        ),
    ]
    assert replaced_entity_ids(rows, {"n1"}, edit_job=True) == frozenset({"e1"})
    assert replaced_entity_ids(rows, {"n1"}, edit_job=False) == frozenset()
    generation = led(HAT, HAT_SPECS, one(HAT, "Remove", "order", "the hat"), edit=False)
    edit = led(HAT, HAT_SPECS, one(HAT, "Remove", "order", "the hat"), edit=True)
    assert generation.edit_job is None
    assert edit.edit_job == "edit-v1"


def test_order_reading_never_narrows_the_retained_negative_quote() -> None:
    check = verdicts(E, ("Đổi", "order", ("bát mì",)), ("thành", "depiction", ()))
    ledger = edit_shape(shapes.EDIT10_V22_VERB)(check)
    assert [fragment.reason for fragment in ledger.folded_fragments] == ["edit_verb_event"]
    assert any(
        item.kind.value == "negative" and item.text == "Đổi bát mì" for item in ledger.requirements
    )


# --- Property: the verdict fold is a subset of the flag-only fold. -------------------------------

CASES: tuple[tuple[str, tuple[Spec, ...]], ...] = (
    (HAT, HAT_SPECS),
    (DOG, DOG_SPECS),
    (CUP, cup_specs("layout")),
    (CUP, cup_specs(None)),
    (TWO, two_specs(False)),
    (TWO, two_specs(True)),
)


@given(
    case=st.integers(min_value=0, max_value=len(CASES) - 1),
    data=st.data(),
)
@settings(max_examples=120, deadline=None)
def test_property_the_verdict_fold_is_a_subset_of_the_flag_only_fold(
    case: int, data: st.DataObject
) -> None:
    prompt, specs = CASES[case]
    flag_only = led(prompt, specs)
    candidates = planner_order_candidates(shapes.envelope(prompt), payload_for(prompt, specs))
    entries: dict[Span, OrderVerdict] = {}
    for candidate in candidates:
        if data.draw(st.booleans()):
            role = data.draw(st.sampled_from(ORDER_ROLES))
            picked = data.draw(
                st.lists(st.sampled_from([(e[0], e[1]) for e in candidate.entities]), max_size=3)
                if candidate.entities
                else st.just([])
            )
            entries[(candidate.start, candidate.end)] = OrderVerdict(
                role=role, taken=tuple(dict.fromkeys(picked)) if role == "order" else ()
            )
    checked = led(prompt, specs, OrderCheckVerdicts(verdicts=entries, response_sha256=SHA))
    assert set(fragments(checked)) <= set(fragments(flag_only))
    if not any(v.role == "order" for v in entries.values()):
        assert checked.folded_fragments == ()


# --- The strict parser. --------------------------------------------------------------------------


def candidate(*entities: tuple[int, int, str]) -> OrderCandidate:
    return OrderCandidate(
        start=0,
        end=6,
        excerpt="Remove",
        segment_index=0,
        segment_text="Remove x y",
        entities=entities,
    )


ONE = (candidate((7, 8, "x"), (9, 10, "y")),)


def reply(*verdicts: dict[str, Any]) -> str:
    return json.dumps({"verdicts": list(verdicts)})


def parse(content: str, candidates: tuple[OrderCandidate, ...] = ONE) -> dict[Span, OrderVerdict]:
    return parse_order_verdicts(content, candidates, max_response_bytes=MAX_BYTES)


def test_the_parser_maps_a_valid_reply_to_source_spans() -> None:
    got = parse(reply({"candidate": 0, "role": "order", "taken": [1]}))
    assert got == {(0, 6): OrderVerdict(role="order", taken=((9, 10),))}


def test_the_parser_drops_the_taken_list_of_a_non_order_role() -> None:
    got = parse(reply({"candidate": 0, "role": "depiction", "taken": [0]}))
    assert got == {(0, 6): OrderVerdict(role="depiction", taken=())}


def test_a_candidate_the_reply_leaves_out_has_no_verdict() -> None:
    assert parse(reply()) == {}


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        "{}",
        '{"verdicts": []} trailing',
        '{"verdicts": [], "extra": 1}',
        '{"verdicts": "x"}',
        reply({"candidate": 0, "role": "order"}),
        reply({"candidate": 0, "role": "order", "taken": [], "extra": 1}),
        reply({"candidate": 0, "role": "remove", "taken": []}),
        reply({"candidate": 0, "role": "ORDER", "taken": []}),
        reply({"candidate": True, "role": "order", "taken": []}),
        reply({"candidate": "0", "role": "order", "taken": []}),
        reply({"candidate": 0.0, "role": "order", "taken": []}),
        reply({"candidate": -1, "role": "order", "taken": []}),
        reply({"candidate": 1, "role": "order", "taken": []}),
        reply(
            {"candidate": 0, "role": "order", "taken": []},
            {"candidate": 0, "role": "depiction", "taken": []},
        ),
        reply({"candidate": 0, "role": "order", "taken": [2]}),
        reply({"candidate": 0, "role": "order", "taken": [-1]}),
        reply({"candidate": 0, "role": "order", "taken": [0, 0]}),
        reply({"candidate": 0, "role": "order", "taken": [True]}),
        reply({"candidate": 0, "role": "order", "taken": ["0"]}),
        reply({"candidate": 0, "role": "depiction", "taken": [5]}),
    ],
)
def test_the_parser_refuses_the_whole_reply_on_any_structural_violation(content: str) -> None:
    with pytest.raises(OrderCheckReplyError):
        parse(content)


def test_the_parser_refuses_an_oversized_reply() -> None:
    padded = reply({"candidate": 0, "role": "order", "taken": []})
    with pytest.raises(OrderCheckReplyError):
        parse_order_verdicts(padded, ONE, max_response_bytes=len(padded) - 1)


def test_the_parser_refuses_more_verdicts_than_the_protocol_allows() -> None:
    rows = [{"candidate": 0, "role": "unsure", "taken": []}] * (MAX_ORDER_CANDIDATES + 1)
    with pytest.raises(OrderCheckReplyError):
        parse(reply(*rows))


def test_render_refuses_zero_or_too_many_candidates_and_oversized_entity_lists() -> None:
    with pytest.raises(ValueError):
        render_order_check(())
    with pytest.raises(ValueError):
        render_order_check(ONE * (MAX_ORDER_CANDIDATES + 1))
    many = candidate(*((i, i + 1, "x") for i in range(MAX_ORDER_ENTITIES + 1)))
    with pytest.raises(ValueError):
        render_order_check((many,))


def test_the_rendered_request_is_text_only_and_bound_to_its_revision() -> None:
    rendered = render_order_check(ONE)
    assert rendered.prompt_revision == "FOLD_ORDER_CHECK_V03" == ORDER_CHECK_REVISION
    assert rendered.candidates == ONE
    body = json.loads(
        rendered.user_text.split("\nOUTPUT_SCHEMA:\n")[0].removeprefix("CANDIDATES:\n")
    )
    assert body == [
        {"candidate": 0, "segment": "Remove x y", "excerpt": "Remove", "entities": ["x", "y"]}
    ]
    assert rendered.sha256 == render_order_check(ONE).sha256
    assert rendered.sha256 != render_order_check((candidate(),)).sha256


def test_v02_is_v01_plus_the_one_attachment_rule_and_both_stay_renderable() -> None:
    v01 = render_order_check(ONE, revision="FOLD_ORDER_CHECK_V01")
    v02 = render_order_check(ONE, revision="FOLD_ORDER_CHECK_V02")
    assert v01.prompt_revision == "FOLD_ORDER_CHECK_V01"
    assert v02.prompt_revision == "FOLD_ORDER_CHECK_V02"
    # Same request body and schema; only the system text (one added rule) and the digest differ.
    assert v01.user_text == v02.user_text and v01.response_schema == v02.response_schema
    assert v01.sha256 != v02.sha256
    head, tail = v01.system_text.split(" Any language.")
    assert v02.system_text.startswith(head) and v02.system_text.endswith(" Any language." + tail)
    added = v02.system_text[len(head) : -len(" Any language." + tail)]
    assert "directly follows a noun phrase" in added and "set off from that noun phrase" in added
    # Language-neutral by construction: no per-language rule or word list (decision 569, S27).
    assert not any(ord(char) > 127 for char in v02.system_text)
    # V01 is exactly the text of the first records (712 characters, probes 1 and 2); V02 is pinned
    # so that a prompt edit needs a new revision name.
    assert hashlib.sha256(v01.system_text.encode()).hexdigest() == V01_TEXT_SHA256
    assert hashlib.sha256(v02.system_text.encode()).hexdigest() == V02_TEXT_SHA256


def test_v03_is_v01_plus_the_one_agent_rule_and_all_revisions_stay_renderable() -> None:
    v01 = render_order_check(ONE, revision="FOLD_ORDER_CHECK_V01")
    v02 = render_order_check(ONE, revision="FOLD_ORDER_CHECK_V02")
    v03 = render_order_check(ONE, revision="FOLD_ORDER_CHECK_V03")
    assert v03.prompt_revision == "FOLD_ORDER_CHECK_V03"
    assert v01.user_text == v03.user_text and v01.response_schema == v03.response_schema
    assert len({v01.sha256, v02.sha256, v03.sha256}) == 3
    head, tail = v01.system_text.split(" Any language.")
    assert v03.system_text.startswith(head) and v03.system_text.endswith(" Any language." + tail)
    added = v03.system_text[len(head) : -len(" Any language." + tail)]
    # The rule decides by who performs the act and says punctuation and word order are no cue;
    # V02's punctuation cue is gone. No per-language rule or word list (decision 569, S27).
    assert "who performs it and on what" in added
    assert "never by punctuation or word order" in added
    assert "set off" not in added and "comma" not in added
    assert not any(ord(char) > 127 for char in v03.system_text)
    assert hashlib.sha256(v03.system_text.encode()).hexdigest() == V03_TEXT_SHA256
    assert hashlib.sha256(v02.system_text.encode()).hexdigest() == V02_TEXT_SHA256


def test_an_unknown_revision_is_refused_not_mapped_to_another_text() -> None:
    for name in ("FOLD_ORDER_CHECK_V04", "FOLD_ORDER_CHECK_V0", "", "v03"):
        with pytest.raises(ValueError, match="unknown order check revision"):
            render_order_check(ONE, revision=name)


# --- run_order_check: every failure keeps every event. -------------------------------------------


class Checker:
    """A labelled scripted checker double: one reply or error per call, optional delay."""

    def __init__(self, outputs: list[str | Exception], *, delay: float = 0.0) -> None:
        self.outputs = list(outputs)
        self.delay = delay
        self.calls: list[dict[str, Any]] = []

    async def check_order(self, **kwargs: Any) -> PlannerProviderCompletion:
        self.calls.append(kwargs)
        if self.delay:
            await asyncio.sleep(self.delay)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return PlannerProviderCompletion(
            provider_id="double",
            model_id="double",
            content=output,
            sha256=hashlib.sha256(output.encode()).hexdigest(),
        )


async def run(checker: Any, *, timeout: float = 5.0, budget: float = 30.0) -> Any:
    now = asyncio.get_running_loop().time()
    return await run_order_check(
        checker,
        request_id="r1",
        allow_cloud=False,
        attempt="normal",
        candidates=ONE,
        timeout_seconds=timeout,
        deadline=now + budget,
        work_deadline=now + budget,
        max_response_bytes=MAX_BYTES,
    )


@pytest.mark.asyncio
async def test_a_completed_check_reports_confirmed_and_binds_the_reply_hash() -> None:
    text = reply({"candidate": 0, "role": "order", "taken": [0]})
    run_ = await run(Checker([text]))
    assert run_.evidence.outcome == "completed" and run_.evidence.confirmed == 1
    assert run_.evidence.response_sha256 == hashlib.sha256(text.encode()).hexdigest()
    assert run_.verdicts.response_sha256 == run_.evidence.response_sha256
    assert run_.verdicts.verdicts[(0, 6)].role == "order"


@pytest.mark.asyncio
async def test_the_evidence_names_the_revision_that_was_asked_and_the_prompt_sent() -> None:
    text = reply({"candidate": 0, "role": "order", "taken": [0]})
    now = asyncio.get_running_loop().time()
    for revision in ("FOLD_ORDER_CHECK_V01", "FOLD_ORDER_CHECK_V02", "FOLD_ORDER_CHECK_V03"):
        checker = Checker([text])
        run_ = await run_order_check(
            checker,
            request_id="r1",
            allow_cloud=False,
            attempt="normal",
            candidates=ONE,
            timeout_seconds=5.0,
            deadline=now + 30,
            work_deadline=now + 30,
            max_response_bytes=MAX_BYTES,
            revision=revision,
        )
        assert run_.evidence.prompt_revision == revision
        assert checker.calls[0]["prompt"].prompt_revision == revision
    # No revision given: the current one, in the request and in the evidence.
    default = await run(Checker([text]))
    assert default.evidence.prompt_revision == ORDER_CHECK_REVISION


@pytest.mark.asyncio
async def test_a_failed_check_names_the_revision_unless_it_ended_before_rendering() -> None:
    refused = await run(Checker(["garbage"]))
    assert refused.evidence.prompt_revision == ORDER_CHECK_REVISION
    failed = await run(Checker([PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)]))
    assert failed.evidence.prompt_revision == ORDER_CHECK_REVISION
    expired = await run(Checker([reply()]), budget=-1.0)  # ended before a prompt was rendered
    assert expired.evidence.outcome == "deadline_exceeded"
    assert expired.evidence.prompt_revision is None
    assert unsupported_order_check(ONE).evidence.prompt_revision is None


def test_the_evidence_serialisation_omits_an_absent_revision_and_refuses_an_unknown_one() -> None:
    from pydantic import ValidationError

    from image_correction.requirement_ledger import OrderCheckEvidence

    base: dict[str, Any] = {
        "outcome": "provider_failure",
        "candidates": 1,
        "confirmed": 0,
        "elapsed_ms": 3,
    }
    assert "prompt_revision" not in OrderCheckEvidence(**base).model_dump(mode="json")
    for name in ("FOLD_ORDER_CHECK_V02", "FOLD_ORDER_CHECK_V03"):
        named = OrderCheckEvidence(**base, prompt_revision=name)
        assert named.model_dump(mode="json")["prompt_revision"] == name
    with pytest.raises(ValidationError):
        OrderCheckEvidence(**base, prompt_revision="FOLD_ORDER_CHECK_V04")


@pytest.mark.asyncio
async def test_a_depiction_reading_completes_with_zero_confirmed() -> None:
    run_ = await run(Checker([reply({"candidate": 0, "role": "depiction", "taken": []})]))
    assert run_.evidence.outcome == "completed" and run_.evidence.confirmed == 0


@pytest.mark.asyncio
async def test_a_refused_reply_keeps_every_event_and_records_the_hash() -> None:
    run_ = await run(Checker(["garbage"]))
    assert run_.evidence.outcome == "response_refused" and run_.evidence.confirmed == 0
    assert run_.evidence.response_sha256 == hashlib.sha256(b"garbage").hexdigest()
    assert run_.verdicts.verdicts == {}


@pytest.mark.asyncio
async def test_a_provider_failure_keeps_every_event() -> None:
    error = PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    run_ = await run(Checker([error]))
    assert run_.evidence.outcome == "provider_failure" and run_.verdicts.verdicts == {}
    assert run_.evidence.response_sha256 is None


@pytest.mark.asyncio
async def test_a_slow_checker_is_cut_at_its_own_timeout() -> None:
    started = asyncio.get_running_loop().time()
    run_ = await run(Checker([reply()], delay=5.0), timeout=0.05)
    assert run_.evidence.outcome == "deadline_exceeded" and run_.verdicts.verdicts == {}
    assert asyncio.get_running_loop().time() - started < 2.0


@pytest.mark.asyncio
async def test_the_checker_runs_inside_the_planner_work_deadline() -> None:
    # The attempt's work deadline is shorter than the checker's own timeout: the smaller wins.
    checker = Checker([reply()], delay=5.0)
    started = asyncio.get_running_loop().time()
    run_ = await run(checker, timeout=60.0, budget=0.05)
    assert run_.evidence.outcome == "deadline_exceeded"
    assert asyncio.get_running_loop().time() - started < 2.0
    assert checker.calls[0]["work_deadline"] <= started + 0.2


@pytest.mark.asyncio
async def test_an_expired_work_deadline_asks_nothing() -> None:
    checker = Checker([reply()])
    run_ = await run(checker, budget=-1.0)
    assert checker.calls == [] and run_.evidence.outcome == "deadline_exceeded"


@pytest.mark.asyncio
async def test_too_many_candidates_ask_nothing() -> None:
    checker = Checker([reply()])
    now = asyncio.get_running_loop().time()
    run_ = await run_order_check(
        checker,
        request_id="r1",
        allow_cloud=False,
        attempt="normal",
        candidates=ONE * (MAX_ORDER_CANDIDATES + 1),
        timeout_seconds=5.0,
        deadline=now + 30,
        work_deadline=now + 30,
        max_response_bytes=MAX_BYTES,
    )
    assert checker.calls == [] and run_.evidence.outcome == "too_many_candidates"


@pytest.mark.asyncio
async def test_cancellation_is_not_swallowed() -> None:
    checker = Checker([reply()], delay=30.0)
    task = asyncio.ensure_future(run(checker))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_unsupported_run_has_no_verdict_and_names_the_count() -> None:
    run_ = unsupported_order_check(ONE)
    assert run_.evidence is not None
    assert (run_.evidence.outcome, run_.evidence.candidates, run_.evidence.confirmed) == (
        "provider_unsupported",
        1,
        0,
    )
    assert run_.verdicts.verdicts == {} and run_.verdicts.response_sha256 is None


def test_merged_order_check_refuses_a_bad_timeout_or_a_provider_without_the_method() -> None:
    with pytest.raises(ValueError):
        MergedOrderCheck(provider=Checker([]), timeout_seconds=0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MergedOrderCheck(
            provider=Checker([]),  # type: ignore[arg-type]
            timeout_seconds=float("inf"),
        )
    with pytest.raises(ValueError):
        MergedOrderCheck(provider=Checker([]), timeout_seconds=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MergedOrderCheck(provider=object(), timeout_seconds=5.0)  # type: ignore[arg-type]
    assert supports_order_check(Checker([]))
    assert not supports_order_check(object())


# --- The planner service: switch, job kind, evidence, deadlines. ---------------------------------

HAT_REPLY = payload_for(HAT, HAT_SPECS, negative_targets={3: 0}).model_dump_json(exclude_none=True)


class CheckingPlanner(ScriptedProvider):
    """A labelled planner double that can also answer the checker request."""

    def __init__(self, outputs: list[Any], checker: Checker) -> None:
        super().__init__(PlannerProviderKind.LOCAL, outputs)
        self.checker = checker

    async def check_order(self, **kwargs: Any) -> PlannerProviderCompletion:
        return await self.checker.check_order(**kwargs)


def service(primary: Any, *, check_timeout: float | None = 5.0, **extra: Any) -> Any:
    extra.setdefault("local_attempts", 1)
    return make_requirement_planner_service(
        include_source_image=False,
        qwen=primary,
        primary_repair_attempts=0,
        max_attempts=4,
        order_check_timeout_seconds=check_timeout,
        **extra,
    )


def edit_job(raw: str = HAT, *, edit: bool = True) -> Any:
    return invocation("order-check-1", raw=raw).model_copy(update={"edit_instruction": edit})


ORDER_TEXT = reply({"candidate": 0, "role": "order", "taken": [0]})
DEPICTION_TEXT = reply({"candidate": 0, "role": "depiction", "taken": []})


def has_event(result: Any) -> bool:
    return any(item.kind.value == "event" for item in result.ledger.requirements)


@pytest.mark.asyncio
async def test_the_switch_off_never_calls_the_checker_and_folds_on_the_flag() -> None:
    checker = Checker([ORDER_TEXT])
    result = await service(CheckingPlanner([HAT_REPLY], checker), check_timeout=None).plan(
        edit_job()
    )
    assert checker.calls == [] and not has_event(result)
    assert all(item.order_check is None for item in result.ledger.planner_attempts)
    assert all(item.order_check_sha256 is None for item in result.ledger.folded_fragments)


@pytest.mark.asyncio
async def test_an_order_reading_folds_and_binds_the_evidence() -> None:
    checker = Checker([ORDER_TEXT])
    planner = CheckingPlanner([HAT_REPLY], checker)
    result = await service(planner).plan(edit_job())
    assert len(checker.calls) == 1 and planner.calls == [PlannerAttemptKind.NORMAL]
    assert checker.calls[0]["attempt"] == "normal" and not has_event(result)
    evidence = result.ledger.planner_attempts[0].order_check
    assert evidence is not None and (evidence.outcome, evidence.confirmed) == ("completed", 1)
    sha = hashlib.sha256(ORDER_TEXT.encode()).hexdigest()
    assert evidence.response_sha256 == sha
    assert [f.order_check_sha256 for f in result.ledger.folded_fragments] == [sha]


@pytest.mark.asyncio
async def test_a_depiction_reading_keeps_the_event_and_the_job_is_not_folded() -> None:
    checker = Checker([DEPICTION_TEXT])
    result = await service(CheckingPlanner([HAT_REPLY], checker)).plan(edit_job())
    assert has_event(result) and result.ledger.folded_fragments == ()
    assert result.ledger.planner_attempts[0].order_check.confirmed == 0  # type: ignore[union-attr]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outputs", "outcome"),
    [
        (["garbage"], "response_refused"),
        ([PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)], "provider_failure"),
    ],
)
async def test_a_failed_checker_keeps_the_event_and_records_why(
    outputs: list[Any], outcome: str
) -> None:
    result = await service(CheckingPlanner([HAT_REPLY], Checker(outputs))).plan(edit_job())
    assert has_event(result) and result.ledger.folded_fragments == ()
    order_check = result.ledger.planner_attempts[0].order_check
    assert order_check is not None
    assert order_check.outcome == outcome


@pytest.mark.asyncio
async def test_a_slow_checker_is_cut_by_its_own_timeout_inside_the_planner_deadline() -> None:
    checker = Checker([ORDER_TEXT], delay=5.0)
    started = asyncio.get_running_loop().time()
    result = await service(CheckingPlanner([HAT_REPLY], checker), check_timeout=0.05).plan(
        edit_job()
    )
    assert asyncio.get_running_loop().time() - started < 3.0
    assert has_event(result) and result.ledger.folded_fragments == ()
    evidence = result.ledger.planner_attempts[0].order_check
    assert evidence is not None and evidence.outcome == "deadline_exceeded"
    assert checker.calls[0]["work_deadline"] - started <= 0.5


@pytest.mark.asyncio
async def test_a_generation_job_never_calls_the_checker() -> None:
    checker = Checker([ORDER_TEXT])
    result = await service(CheckingPlanner([HAT_REPLY], checker)).plan(edit_job(edit=False))
    assert checker.calls == [] and result.ledger.folded_fragments == ()
    assert all(item.order_check is None for item in result.ledger.planner_attempts)


@pytest.mark.asyncio
async def test_a_reply_with_no_flagged_event_asks_nothing() -> None:
    document = json.loads(HAT_REPLY)
    for item in document["requirements"]:
        if item["kind"] == "event":
            item.pop("requested_edit", None)
            item.pop("covered_by", None)
    unflagged = json.dumps(document)
    checker = Checker([ORDER_TEXT])
    result = await service(CheckingPlanner([unflagged], checker)).plan(edit_job())
    assert checker.calls == []
    assert all(item.order_check is None for item in result.ledger.planner_attempts)


@pytest.mark.asyncio
async def test_a_primary_without_the_method_is_refused_at_construction() -> None:
    plain = ScriptedProvider(PlannerProviderKind.LOCAL, [HAT_REPLY])
    with pytest.raises(ValueError, match="order"):
        service(plain)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [0, 0.0, -1.0, float("inf"), float("nan"), True, 120.0, 500.0])
async def test_an_invalid_check_timeout_is_refused_at_construction(bad: Any) -> None:
    with pytest.raises(ValueError):
        service(CheckingPlanner([HAT_REPLY], Checker([])), check_timeout=bad)


@pytest.mark.asyncio
async def test_a_fallback_without_the_method_records_provider_unsupported() -> None:
    # The primary fails its first reply (garbage), the fallback answers; the fallback cannot check.
    primary = CheckingPlanner(["not-json"], Checker([ORDER_TEXT]))
    fallback = ScriptedProvider(PlannerProviderKind.GEMINI, [HAT_REPLY])
    result = await service(
        primary, fallback=fallback, fallback_enabled=True, local_attempts=1
    ).plan(edit_job().model_copy(update={"allow_cloud": True}))
    last = result.ledger.planner_attempts[-1]
    assert last.order_check is not None and last.order_check.outcome == "provider_unsupported"
    assert has_event(result) and result.ledger.folded_fragments == ()


# v4 regression graphs. The fixture states the target and its carrier by row index.
def scope_row(kind: str, excerpt: str, **fields: Any) -> dict[str, Any]:
    return {"segment": 0, "kind": kind, "excerpt": excerpt, "atomic": True, **fields}


def scope_negative(excerpt: str, target: int, change: str = "object_remove") -> dict[str, Any]:
    return scope_row(
        "negative",
        excerpt,
        depends_on=[target],
        negative_target=target,
        requested_edit=True,
        change_kind=change,
    )


def scope_command(
    excerpt: str, participants: list[int], carriers: list[int], change: str = "object_remove"
) -> dict[str, Any]:
    return scope_row(
        "event",
        excerpt,
        depends_on=participants,
        covered_by=carriers,
        requested_edit=True,
        change_kind=change,
    )


def scope_payload(rows: list[dict[str, Any]]) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(
        current_planner_reply(
            {
                "stage": "requirement_planning",
                "coverage_complete": True,
                "non_visual": [],
                "requirements": rows,
            }
        )
    )


def scope_ledger(
    text: str,
    rows: list[dict[str, Any]],
    *,
    edit: bool = True,
    checked: OrderCheckVerdicts | None = None,
) -> RequirementLedger:
    return ledger_from_planner_payload(
        original=shapes.envelope(text),
        enhanced=None,
        payload=scope_payload(rows),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=shapes.attempts_for(checked),
        edit_instruction=edit,
        order_verdicts=checked,
    )


def removal_rows(command: str = "Remove", entity: str = "hat") -> list[dict[str, Any]]:
    return [
        scope_row("entity", entity),
        scope_negative(entity, 0),
        scope_command(command, [0], [1, 0]),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["standalone", "merged"])
@pytest.mark.parametrize("checked", ["off", "order", "depiction"])
async def test_typed_negative_order_verdict_matches_planner_routes(
    route: str, checked: str
) -> None:
    prompt = "Remove the hat."
    payload = scope_payload(removal_rows(entity="the hat"))
    provider = CheckingPlanner(
        [payload.model_dump_json()],
        Checker([ORDER_TEXT if checked == "order" else DEPICTION_TEXT]),
    )
    if route == "standalone":
        result = await service(provider, check_timeout=None if checked == "off" else 5.0).plan(
            edit_job(prompt)
        )
        ledger = result.ledger
        evidence = ledger.planner_attempts[0]
        trusted = ledger.coverage_verdict is CoverageVerdict.TRUSTED
    else:
        order = None
        if checked != "off":
            deadline = asyncio.get_running_loop().time() + 30.0
            order = await run_order_check(
                provider=provider.checker,
                candidates=planner_order_candidates(shapes.envelope(prompt), payload),
                request_id="typed-negative-route",
                attempt=PlannerAttemptKind.NORMAL.value,
                allow_cloud=False,
                timeout_seconds=5.0,
                deadline=deadline,
                work_deadline=deadline,
                max_response_bytes=MAX_BYTES,
            )
        merged = bind_merged_plan(
            original=shapes.envelope(prompt),
            enhanced=None,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            descriptor=provider.descriptor,
            attempt=PlannerAttemptKind.NORMAL,
            response_sha256=SHA,
            previous_attempts=(),
            edit_instruction=True,
            order_check=order,
        )
        ledger = merged.ledger
        assert ledger is not None
        evidence = merged.attempt
        trusted = merged.trusted
    expected = checked != "depiction"
    assert trusted is expected
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) is expected
    assert evidence.outcome is (
        PlannerAttemptOutcome.SUCCEEDED if expected else PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    )
    assert bool(ledger.folded_fragments) is expected
    assert kept(ledger, "negative", "the hat")
    assert kept(ledger, "entity", "the hat")


@pytest.mark.parametrize(
    ("text", "command", "entity"),
    [
        ("Bỏ chiếc mũ.", "Bỏ", "chiếc mũ"),
        ("去掉帽子。", "去掉", "帽子"),
    ],
)
def test_typed_negative_order_multilingual(text: str, command: str, entity: str) -> None:
    ledger = scope_ledger(text, removal_rows(command, entity))
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert fragments(ledger) == [("edit_verb_event", *span_of(text, command))]
    assert kept(ledger, "negative", entity)


def test_typed_negative_order_split_combining_sequence_reviews() -> None:
    ledger = scope_ledger("Remove a\u0301.", removal_rows(entity="a"))
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert not ledger.folded_fragments


def test_typed_negative_order_contained_attribute_removal() -> None:
    ledger = scope_ledger(
        "Remove the red stripe from the hat.",
        [
            scope_row("entity", "stripe"),
            scope_row("entity", "hat"),
            scope_row("attribute", "red", depends_on=[0]),
            scope_negative("red stripe", 0),
            scope_command("Remove", [0, 1], [0, 3]),
        ],
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert len(ledger.folded_fragments) == 1
    assert kept(ledger, "entity", "hat")


def test_typed_negative_order_predicate_keeps_its_participant() -> None:
    ledger = scope_ledger(
        "A cat not jumping.",
        [
            scope_row("entity", "cat"),
            scope_row("negative", "not jumping", negative_target="predicate", depends_on=[0]),
        ],
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert not ledger.folded_fragments
    assert kept(ledger, "entity", "cat")


@pytest.mark.parametrize("retained", [False, True])
def test_typed_negative_order_replace_then_remove(retained: bool) -> None:
    text = "Replace cup with vase, remove the plate"
    rows = [
        scope_row("entity", "cup", change_kind="object_replace"),
        scope_row("entity", "vase", change_kind="object_add"),
        scope_row("entity", "the plate"),
        scope_negative("cup", 0, "object_replace"),
        scope_negative("the plate", 2),
        scope_command("Replace", [0, 1], [0, 1, 3], "object_replace"),
        scope_command("remove", [2], [2, 4]),
    ]
    if retained:
        text += " near plate"
        rows.append(scope_row("relation", "near plate", depends_on=[2]))
    ledger = scope_ledger(text, rows)
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) is not retained
    if retained:
        assert "planner_binding_negative_scope" in {item.code for item in ledger.diagnostics}
    else:
        assert len(ledger.folded_fragments) == 2
        assert kept(ledger, "entity", "vase")


@pytest.mark.parametrize("both_carriers", [True, False])
def test_typed_negative_order_coordinated_shared_span(both_carriers: bool) -> None:
    ledger = scope_ledger(
        "Remove hat and scarf.",
        [
            scope_row("entity", "hat"),
            scope_row("entity", "scarf"),
            scope_negative("hat and scarf", 0),
            scope_negative("hat and scarf", 1),
            scope_command("Remove", [0, 1], [2, 3] if both_carriers else [0, 2]),
        ],
    )
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) is both_carriers
    assert len(ledger.folded_fragments) == int(both_carriers)
    assert len([item for item in ledger.requirements if item.kind.value == "negative"]) == 2


@pytest.mark.parametrize("carrier", ["target-only", "unrelated", "missing", "illegal-dependency"])
def test_typed_negative_order_requires_exact_negative_carrier(carrier: str) -> None:
    text = "Remove hat and scarf."
    rows = [
        scope_row("entity", "hat"),
        scope_negative("hat", 0),
        scope_row("entity", "scarf"),
        scope_negative("scarf", 2),
        scope_command("Remove", [0], {"target-only": [0], "unrelated": [3]}.get(carrier, [])),
    ]
    if carrier == "illegal-dependency":
        rows[-1].update(depends_on=[1], covered_by=[1])
        with pytest.raises(ValueError, match="entity"):
            scope_payload(rows)
        return
    ledger = scope_ledger(text, rows)
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_binding_negative_scope" in {item.code for item in ledger.diagnostics}
    assert not ledger.folded_fragments


def test_typed_negative_order_reviews_an_unflagged_negative_carrier() -> None:
    rows = removal_rows()
    rows[1].pop("requested_edit")

    ledger = scope_ledger("Remove hat.", rows)

    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_binding_negative_scope" in {item.code for item in ledger.diagnostics}
    assert not ledger.folded_fragments


def test_typed_negative_order_is_never_discharged_in_generation() -> None:
    text = "Remove hat."
    rows = removal_rows()
    ledger = scope_ledger(text, rows, edit=False)
    analysis = analyse_planner_reply(shapes.envelope(text), scope_payload(rows))
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert not ledger.folded_fragments


@given(
    edit=st.booleans(),
    confirmed=st.booleans(),
    carries_negative=st.booleans(),
    affirmative=st.booleans(),
    flagged=st.booleans(),
)
@settings(max_examples=32, deadline=None)
def test_property_typed_negative_order_exempts_only_a_discharged_command(
    edit: bool, confirmed: bool, carries_negative: bool, affirmative: bool, flagged: bool
) -> None:
    text = "Remove hat beside cup."
    rows = removal_rows()
    rows.append(scope_row("entity", "cup"))
    if not flagged:
        rows[2].pop("requested_edit")
        rows[2].pop("covered_by")
    elif not carries_negative:
        rows[2]["covered_by"] = [0]
    if affirmative:
        rows.append(scope_row("relation", "beside cup", depends_on=[0, 3]))
    checked = verdicts(text, ("Remove", "order" if confirmed else "depiction", ()))
    ledger = scope_ledger(text, rows, edit=edit, checked=checked)
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) is (
        edit and confirmed and carries_negative and not affirmative and flagged
    )


def test_typed_negative_order_preserves_repair_hold_and_legacy_refusal() -> None:
    text = "Remove hat."
    rows = removal_rows()
    current = scope_ledger(text, rows)
    assert current.coverage_verdict is CoverageVerdict.TRUSTED
    assert repair_raises_edit_command(frozenset(), current.folded_fragments)
    assert not repair_raises_edit_command(
        frozenset({span_of(text, "Remove")}), current.folded_fragments
    )
    body = scope_payload(rows).model_dump(mode="json", exclude_none=True)
    body["contract_version"] = "3"
    body.pop("source_selectors")
    for row in body["requirements"]:
        row.pop("negative_target", None)
    legacy = ledger_from_planner_payload(
        original=shapes.envelope(text),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(body),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
    )
    assert legacy.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
