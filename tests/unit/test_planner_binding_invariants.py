"""R3 planner contract attempt 2: fan-out, identity text, repair monotonicity, illustrations.

Bug classes (tasks/R3_PLANNER_CONTRACT_TASK.md, Attempt 2):
F1 worked examples that do not satisfy their own contract; F2 fan-out binding when the
excerpt names no entity; F3 a repair that drops or coarsens a requirement; F5 an entity
extracted from inside identity text.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_requirement_provider import claude_planner_descriptor
from image_correction.requirement_ledger import (
    CoverageVerdict,
    RequirementLedger,
    RequirementPlannerPayload,
    assess_coverage,
    planner_segments,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    PLANNER_ILLUSTRATIONS,
    PlannerAttemptKind,
    PlannerProviderKind,
    RequirementPlannerService,
    _reply_obligations,
    _trusted,
    render_requirement_planner_prompt,
)
from tests.unit.test_planner_contract_v3 import (
    CHALKBOARD,
    VASE,
    VASE_ITEMS,
    Item,
    blocking,
    build,
    env,
    invocation,
    is_trusted,
    issues,
    planner_service,
    wire,
    without,
)
from tests.unit.test_requirement_planner import ScriptedProvider

GREEN_BOWL = "A red cup beside a green bowl."
GREEN_BOWL_ITEMS: list[Item] = [
    ("A red cup", "entity", None),
    ("a green bowl", "entity", None),
    ("beside", "relation", [0, 1]),
]
CUPS = "A red cup beside a blue plate near a green bowl."
CUP_ENTITIES: list[Item] = [
    ("cup", "entity", None),
    ("plate", "entity", None),
    ("bowl", "entity", None),
]


def illustration_items(index: int) -> list[Item]:
    _segment, _sentence, items = PLANNER_ILLUSTRATIONS[index]
    return [(text, kind, None if deps is None else list(deps)) for text, kind, deps in items]


@pytest.mark.parametrize("index", [0, 1], ids=["vase", "chalkboard"])
def test_every_prompt_illustration_is_a_trusted_ledger(index: int) -> None:
    # F1: the examples shown to the model must satisfy the contract they teach.
    _segment, sentence, _items = PLANNER_ILLUSTRATIONS[index]
    items = illustration_items(index)
    assert blocking(sentence, items) == []
    assert is_trusted(build(sentence, items))


def test_prompt_illustrations_state_their_own_indexes() -> None:
    assert [item[1] for item in PLANNER_ILLUSTRATIONS] == [VASE, CHALKBOARD]
    prompt = render_requirement_planner_prompt(
        invocation(),
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
        max_atomic_excerpt_units=4,
    )
    text = prompt.system_text
    assert '""' not in text
    for _segment, _sentence, items in PLANNER_ILLUSTRATIONS:
        for position, (excerpt, kind, depends) in enumerate(items):
            if depends is None:
                assert f'"{excerpt}" {kind} {position};' in text or (
                    f'"{excerpt}" {kind} {position}.' in text
                )
                continue
            targets = ",".join(map(str, depends))
            assert f'"{excerpt}" {kind} [{targets}]' in text
            assert all(items[target][1] == "entity" for target in depends)
    # The shelf is entity 5 and the relation names it, the defect of the first attempt.
    assert '"a stone shelf" entity 5; "on a stone shelf" relation [0,5]' in text


def test_illustration_sentences_are_not_registered_probe_prompts() -> None:
    from tests.unit.test_planner_contract_v3 import ROOT

    for path in (ROOT / "tasks").glob("*.md"):
        if path.name.startswith("R3_PLANNER_CONTRACT"):
            continue
        body = path.read_text(encoding="utf-8")
        assert all(sentence not in body for _s, sentence, _i in PLANNER_ILLUSTRATIONS)


@pytest.mark.parametrize(
    ("text", "items", "targets"),
    [
        (CUPS, [*CUP_ENTITIES, ("green", "attribute", None)], [0, 1, 2]),
        (CUPS, [*CUP_ENTITIES, ("green", "attribute", None)], [1, 2]),
        (CUPS, [*CUP_ENTITIES, ("blue", "attribute", None)], [0, 1]),
        (
            "Three red cups and a plate.",
            [("red cups", "entity", None), ("a plate", "entity", None), ("Three", "count", None)],
            [0, 1],
        ),
        (
            'A mug printed with "ACME" beside a plate.',
            [
                ("A mug", "entity", None),
                ("a plate", "entity", None),
                ('"ACME"', "identity", None),
            ],
            [0, 1],
        ),
        (
            # The excerpt contains cup, so the contained set is {0}: any extra target is a fan-out.
            CUPS,
            [*CUP_ENTITIES, ("red cup", "attribute", None)],
            [0, 1],
        ),
    ],
    ids=["green-all", "green-two", "blue-two", "count", "identity", "contained-plus-extra"],
)
def test_attribute_count_identity_fan_out_is_refused(
    text: str, items: list[Item], targets: list[int]
) -> None:
    # F2: an attribute, count or identity binds the entities its excerpt contains or, when it
    # contains none, exactly one subject. Anything wider is refused, never trusted.
    last = items[-1]
    wide = [*items[:-1], (last[0], last[1], targets)]
    assert "binding_fan_out" in issues(text, wide)
    assert not is_trusted(build(text, wide))
    assert build(text, wide).requirements == ()


@pytest.mark.parametrize(
    ("text", "items", "targets"),
    [
        (CUPS, [*CUP_ENTITIES, ("green", "attribute", None)], [2]),
        (CUPS, [*CUP_ENTITIES, ("red cup", "attribute", None)], [0]),
        (
            "Three red cups and a plate.",
            [("red cups", "entity", None), ("a plate", "entity", None), ("Three", "count", None)],
            [0],
        ),
    ],
    ids=["one-subject", "contained-equal", "count-one"],
)
def test_single_subject_and_exactly_contained_bindings_stay_valid(
    text: str, items: list[Item], targets: list[int]
) -> None:
    last = items[-1]
    good = [*items[:-1], (last[0], last[1], targets)]
    assert blocking(text, good) == []


@pytest.mark.parametrize("kind", ["relation", "event"])
def test_participant_kinds_may_still_list_several_entities(kind: str) -> None:
    items: list[Item] = [*CUP_ENTITIES, ("beside", kind, [0, 1, 2])]
    assert blocking(CUPS, items) == []


def test_negative_binding_to_several_entities_is_a_participant_list() -> None:
    text = "A red cup and a plate, no bowl."
    items: list[Item] = [
        ("red cup", "entity", None),
        ("a plate", "entity", None),
        ("no bowl", "negative", [0, 1]),
    ]
    assert blocking(text, items) == []


def test_stored_v3_ledger_with_fan_out_is_rejected_on_load() -> None:
    good = build(GREEN_BOWL, [*GREEN_BOWL_ITEMS, ("green", "attribute", [1])])
    assert is_trusted(good)
    stored = good.model_dump(mode="json")
    green = next(item for item in stored["requirements"] if item["text"] == "green")
    green["depends_on"] = [
        item["id"] for item in stored["requirements"] if item["kind"] == "entity"
    ]
    with pytest.raises(ValidationError, match="more subjects"):
        RequirementLedger.model_validate(stored)


@given(st.sets(st.integers(min_value=0, max_value=2), min_size=1, max_size=3))
@settings(max_examples=40, deadline=None)
def test_property_single_subject_binding_accepts_exactly_one_target(targets: set[int]) -> None:
    ordered = sorted(targets)
    green = blocking(CUPS, [*CUP_ENTITIES, ("green", "attribute", ordered)])
    assert (green == []) is (len(ordered) == 1)
    assert blocking(CUPS, [*CUP_ENTITIES, ("beside", "relation", ordered)]) == []


@given(st.sets(st.integers(min_value=0, max_value=2), min_size=1, max_size=3))
@settings(max_examples=40, deadline=None)
def test_property_contained_entity_fixes_the_exact_target_set(extra: set[int]) -> None:
    # "red cup" contains the cup (0): the only valid set is exactly {0}.
    targets = sorted({0, *extra})
    result = blocking(CUPS, [*CUP_ENTITIES, ("red cup", "attribute", targets)])
    assert (result == []) is (targets == [0])


IDENTITY_ROWS = [
    (
        'A wall sign reads "NO SMOKING".',
        [("A wall sign", "entity", None), ("reads", "event", [0])],
        "NO SMOKING",
        "SMOKING",
        0,
    ),
    (
        'A store front with a banner reading "NO PETS ALLOWED".',
        [
            ("A store front", "entity", None),
            ("a banner", "entity", None),
            ("with", "relation", [0, 1]),
            ("reading", "event", [1]),
        ],
        "NO PETS ALLOWED",
        "PETS",
        1,
    ),
]


@pytest.mark.parametrize(("text", "scene", "identity", "inner", "owner"), IDENTITY_ROWS)
def test_entity_inside_identity_text_is_refused(
    text: str, scene: list[Item], identity: str, inner: str, owner: int
) -> None:
    # F5: identity text is not a scene. Binding the identity to the nested entity (the
    # shape that satisfies the superset rule) must still be refused.
    nested_index = len(scene) + 1
    nested = [*scene, (identity, "identity", [nested_index]), (inner, "entity", None)]
    assert "binding_entity_in_identity" in issues(text, nested)
    result = build(text, nested)
    assert not is_trusted(result)
    assert all(item.text != inner for item in result.requirements)
    # Control: the identity bound to the scene entity that carries the text is trusted.
    plain = [*scene, (identity, "identity", [owner])]
    assert blocking(text, plain) == []
    assert is_trusted(build(text, plain))


def test_entity_inside_identity_text_is_refused_for_any_nested_position() -> None:
    text = 'A banner reading "NO PETS ALLOWED today".'
    scene: list[Item] = [("A banner", "entity", None), ("reading", "event", [0])]
    for inner in ("PETS", "ALLOWED", "today", "NO PETS"):
        items = [*scene, ("NO PETS ALLOWED today", "identity", [0]), (inner, "entity", None)]
        assert "binding_entity_in_identity" in issues(text, items), inner


def test_identity_equal_to_its_entity_is_not_nested() -> None:
    text = 'A cup printed with "ACME".'
    items: list[Item] = [("A cup", "entity", None), ("ACME", "identity", [0])]
    assert "binding_entity_in_identity" not in issues(text, items)


def test_atomic_limit_is_bounded_by_the_configuration_ceiling() -> None:
    payload = RequirementPlannerPayload.model_validate(wire([("red cup", "entity", None)]))
    original = env("red cup")
    for bad in (0, 65, True, 4.0):
        with pytest.raises(ValueError, match="atomic excerpt unit limit"):
            resolve_planner_payload(
                original,
                payload,
                max_atomic_excerpt_units=bad,  # type: ignore[arg-type]
            )
        with pytest.raises(ValueError, match="atomic excerpt unit limit"):
            planner_segments(original, max_atomic_excerpt_units=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="atomic excerpt unit limit"):
            assess_coverage(
                original,
                (),
                max_atomic_excerpt_units=bad,  # type: ignore[arg-type]
                min_blocking_uncovered_run_units=1,
                max_uncovered_unit_fraction=0.34,
            )
    resolve_planner_payload(original, payload, max_atomic_excerpt_units=64)


def test_primary_repair_attempts_is_a_required_keyword() -> None:
    provider = ScriptedProvider(PlannerProviderKind.QWEN, [])
    with pytest.raises(TypeError, match="primary_repair_attempts"):
        RequirementPlannerService(  # type: ignore[call-arg]
            qwen=provider,
            include_source_image=False,
            max_atomic_excerpt_units=4,
            min_blocking_uncovered_run_units=1,
            max_uncovered_unit_fraction=0.34,
            timeout_seconds=30.0,
        )


def claude_provider(replies: list[str]) -> Any:
    provider = ScriptedProvider(PlannerProviderKind.QWEN, replies)
    provider.descriptor = claude_planner_descriptor("claude-haiku-5-5")
    return provider


def plan_with_repair(text: str, first: list[Item], second: list[Item]) -> tuple[Any, Any]:
    provider = claude_provider([json.dumps(wire(first)), json.dumps(wire(second))])
    work = invocation(raw=text, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(provider, repair=1).plan(work))
    return result, provider


def dropped_code(result: Any) -> bool:
    return "planner_repair_dropped_requirement" in {d.code for d in result.ledger.diagnostics}


def test_repair_that_coarsens_attributes_into_entities_is_not_trusted() -> None:
    # F3, Gemini form: the first reply keeps "vintage" and "red" as attributes; the repair
    # folds them into entity titles. Every word is covered, so the ledger alone is trusted.
    text = "A vintage red sports coupe parked beside a gate."
    first: list[Item] = [
        ("sports coupe", "entity", None),
        ("vintage", "attribute", [0]),
        ("red", "attribute", [0]),
        ("a gate", "entity", None),
        ("beside", "relation", [0, 3]),
    ]
    coarse: list[Item] = [
        ("A vintage red", "entity", None),
        ("sports coupe", "entity", None),
        ("parked beside", "relation", [1, 3]),
        ("a gate", "entity", None),
    ]
    assert not is_trusted(build(text, first))
    assert is_trusted(build(text, coarse))
    result, provider = plan_with_repair(text, first, coarse)
    assert len(provider.calls) == 2
    assert not _trusted(result.ledger) and dropped_code(result)


def test_repair_that_absorbs_a_negative_into_an_entity_is_not_trusted() -> None:
    first = without(VASE_ITEMS, "a stone shelf", "stone", "on a stone shelf")
    absorbed = [
        ("no water inside", "entity", None) if item[0] == "no water inside" else item
        for item in VASE_ITEMS
    ]
    assert not is_trusted(build(VASE, first))
    assert is_trusted(build(VASE, absorbed))
    result, _provider = plan_with_repair(VASE, first, absorbed)
    assert not _trusted(result.ledger) and dropped_code(result)


def test_repair_that_fixes_a_binding_refusal_keeps_the_obligations() -> None:
    # The first reply fans out, so its binding is refused and its ledger holds no
    # requirements; the obligations still come from the reply the model wrote.
    fan = [*GREEN_BOWL_ITEMS, ("red", "attribute", [0]), ("green", "attribute", [0, 1])]
    fixed = [*GREEN_BOWL_ITEMS, ("red", "attribute", [0]), ("green", "attribute", [1])]
    lost = [*GREEN_BOWL_ITEMS, ("red", "attribute", [0])]
    assert "binding_fan_out" in issues(GREEN_BOWL, fan)
    assert is_trusted(build(GREEN_BOWL, lost))
    result, provider = plan_with_repair(GREEN_BOWL, fan, fixed)
    assert len(provider.calls) == 2 and _trusted(result.ledger) and not dropped_code(result)
    result, _provider = plan_with_repair(GREEN_BOWL, fan, lost)
    assert dropped_code(result) and not _trusted(result.ledger)


def test_repair_obligations_come_only_from_a_reply_that_resolved() -> None:
    original = env(VASE)
    reply = json.dumps(wire(VASE_ITEMS))
    obligations = _reply_obligations(
        original, reply, max_response_bytes=1_048_576, max_atomic_excerpt_units=4
    )
    kinds = {kind.value for _s, _e, kind in obligations}
    assert "entity" not in kinds and {"count", "attribute", "negative", "relation"} <= kinds
    for bad in (None, "{", "[]", json.dumps({"contract_version": "3"})):
        assert (
            _reply_obligations(
                original, bad, max_response_bytes=1_048_576, max_atomic_excerpt_units=4
            )
            == frozenset()
        )


@given(st.sets(st.integers(min_value=0, max_value=len(VASE_ITEMS) - 1)))
@settings(max_examples=40, deadline=None)
def test_property_a_repair_is_trusted_only_when_it_keeps_every_obligation(
    removed: set[int],
) -> None:
    # Invariant: trusted(repaired) implies obligations(first) is a subset of the repaired
    # non-entity (span, kind) pairs. The first reply leaves the shelf uncovered.
    first = without(VASE_ITEMS, "a stone shelf", "stone", "on a stone shelf")
    names = {VASE_ITEMS[index][0] for index in removed}
    second = without(VASE_ITEMS, *names)
    try:
        repaired = build(VASE, second)
    except (ValueError, ValidationError):
        return
    original = env(VASE)
    wanted = _reply_obligations(
        original, json.dumps(wire(first)), max_response_bytes=1_048_576, max_atomic_excerpt_units=4
    )
    kept = {(i.source.start, i.source.end, i.kind) for i in repaired.requirements}
    result, _provider = plan_with_repair(VASE, first, second)
    if _trusted(result.ledger):
        assert wanted <= kept
    elif is_trusted(repaired):
        assert not wanted <= kept
        assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


def test_repair_rendering_extends_the_system_text_and_adds_a_bounded_delta() -> None:
    # The local slot guard (tests/unit/test_planner_binding.py) bounds the NORMAL rendering.
    # RESIDUAL: its 23-42 byte headroom cannot absorb a REPAIR rendering, which also carries the
    # previous reply and the problems, so a byte upper bound for a Qwen repair is not proven;
    # the real tokenizer count is not_run. What is checked here is the delta's structure.
    work = invocation(raw="red cup plate")
    previous = json.dumps(wire([("red cup", "entity", None)]), separators=(",", ":"))
    payload = RequirementPlannerPayload.model_validate(wire([("red cup", "entity", None)]))
    feedback = resolve_planner_payload(env("red cup plate"), payload, max_atomic_excerpt_units=4)[1]
    assert feedback, "the partial reply must leave a problem to report"
    kwargs: dict[str, Any] = {"include_source_image": False, "max_atomic_excerpt_units": 4}
    normal = render_requirement_planner_prompt(
        work, attempt=PlannerAttemptKind.NORMAL, previous_content=None, **kwargs
    )
    repair = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.REPAIR,
        previous_content=previous,
        feedback=feedback,
        **kwargs,
    )
    assert repair.system_text.startswith(normal.system_text)
    delta = len(repair.user_text.encode()) - len(normal.user_text.encode())
    problem_bytes = sum(len(item.detail.encode()) + 128 for item in feedback)
    assert 0 < delta <= 2 * len(previous.encode()) + problem_bytes + 512
