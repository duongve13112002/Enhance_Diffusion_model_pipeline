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
    ExtractionMethod,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    assess_coverage,
    ledger_from_planner_payload,
    planner_segments,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    PLANNER_ILLUSTRATIONS,
    PlannerAttemptKind,
    PlannerProviderError,
    PlannerProviderKind,
    _reply_obligations,
    _trusted,
    _unmet_obligations,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_planner_contract_v3 import (
    CAT_CHAIR,
    ROOT,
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
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload
from tests.unit.test_requirement_planner import invocation as plain_invocation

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


# N2: one 5-unit phrase of each non-entity kind; the atomic limit is 4 units.
LONG_SENTENCE = "A cat is lying down quietly on the mat."
LONG_PHRASE = "is lying down quietly on"
LONG_ENTITIES: list[Item] = [("A cat", "entity", None), ("the mat", "entity", None)]
LONG_KINDS: dict[str, list[int]] = {
    "negative": [0, 1],
    "relation": [0, 1],
    "event": [0, 1],
    "identity": [0],
    "attribute": [0],
    "count": [0],
}
# Covers every word on its own (trusted if it were the only reply) yet holds no long-kind item.
LONG_DROPPED: list[Item] = [
    ("A cat", "entity", None),
    ("is lying", "entity", None),
    ("down quietly on", "entity", None),
    ("the mat", "entity", None),
]
LONGNEG_TEXT = "A vase on a shelf, no water inside the vase."
LONGNEG_HEAD: list[Item] = [
    ("A vase", "entity", None),
    ("a shelf", "entity", None),
    ("on", "relation", [0, 1]),
]
LONGNEG_FIRST: list[Item] = [*LONGNEG_HEAD, ("no water inside the vase", "negative", [0])]
# The Opus probe: the negative is gone and "no water" became a required entity.
LONGNEG_DROPPED: list[Item] = [
    *LONGNEG_HEAD,
    ("no water", "entity", None),
    ("the vase", "entity", None),
    ("inside", "relation", [3, 4]),
]
LONGNEG_SPLIT: list[Item] = [
    *LONGNEG_HEAD,
    ("no water inside", "negative", [0]),
    ("the vase", "entity", None),
]
COUPE = "A vintage red sports coupe parked beside a gate."
# Each form is a first reply that is refused (fan-out), so a Claude and a Qwen primary both
# repair it; the repaired reply alone is trusted but lost an obligation of the first.
VASE_FAN: list[Item] = [
    ("stone", "attribute", [0, 7]) if item[0] == "stone" else item for item in VASE_ITEMS
]
REPAIR_FORMS: dict[str, tuple[str, list[Item], list[Item]]] = {
    "dropped-colours": (
        GREEN_BOWL,
        [*GREEN_BOWL_ITEMS, ("red", "attribute", [0]), ("green", "attribute", [0, 1])],
        [*GREEN_BOWL_ITEMS],
    ),
    "coarsened-attributes": (
        COUPE,
        [
            ("sports coupe", "entity", None),
            ("vintage", "attribute", [0]),
            ("red", "attribute", [0, 3]),
            ("a gate", "entity", None),
            ("beside", "relation", [0, 3]),
        ],
        [
            ("A vintage red", "entity", None),
            ("sports coupe", "entity", None),
            ("parked beside", "relation", [1, 3]),
            ("a gate", "entity", None),
        ],
    ),
    "negative-absorbed-into-entity": (
        VASE,
        VASE_FAN,
        [
            ("no water inside", "entity", None) if item[0] == "no water inside" else item
            for item in VASE_ITEMS
        ],
    ),
}


def illustration_items(index: int) -> list[Item]:
    _segment, _sentence, items = PLANNER_ILLUSTRATIONS[index]
    return [(text, kind, None if deps is None else list(deps)) for text, kind, deps in items]


@pytest.mark.parametrize("index", [0, 1], ids=["vase", "cat-chair"])
def test_every_prompt_illustration_is_a_trusted_ledger(index: int) -> None:
    # F1: the examples shown to the model must satisfy the contract they teach.
    _segment, sentence, _items = PLANNER_ILLUSTRATIONS[index]
    items = illustration_items(index)
    assert blocking(sentence, items) == []
    assert is_trusted(build(sentence, items))


def test_prompt_illustrations_state_their_own_indexes() -> None:
    assert [item[1] for item in PLANNER_ILLUSTRATIONS] == [VASE, CAT_CHAIR]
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


def test_atomic_limit_has_a_floor_and_no_source_ceiling() -> None:
    payload = RequirementPlannerPayload.model_validate(wire([("red cup", "entity", None)]))
    original = env("red cup")
    # Decision 315: 65 was the former source ceiling; the profile value alone bounds it now.
    assert planner_segments(original, max_atomic_excerpt_units=65)
    for bad in (0, -1, True, 4.0):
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
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    with pytest.raises(TypeError, match="primary_repair_attempts"):
        make_requirement_planner_service(  # type: ignore[call-arg]
            qwen=provider,
            include_source_image=False,
            max_atomic_excerpt_units=4,
            min_blocking_uncovered_run_units=1,
            max_uncovered_unit_fraction=0.34,
            timeout_seconds=30.0,
        )


def claude_provider(replies: list[str]) -> Any:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, replies)
    provider.descriptor = claude_planner_descriptor("claude-haiku-5-5")
    return provider


def qwen_provider(replies: list[str]) -> Any:
    return ScriptedProvider(PlannerProviderKind.LOCAL, replies)


# Decision 276 names no provider: every repair path is held to the first reply.
PROVIDERS = {"claude": claude_provider, "qwen": qwen_provider}


def plan_with_repair(
    text: str, first: list[Item], second: list[Item], *, provider: str = "claude"
) -> tuple[Any, Any]:
    scripted = PROVIDERS[provider]([json.dumps(wire(first)), json.dumps(wire(second))])
    work = invocation(raw=text, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    # Only a Claude primary has a configured repair; a Qwen primary always repairs once.
    repair = 1 if provider == "claude" else 0
    result = asyncio.run(planner_service(scripted, repair=repair).plan(work))
    return result, scripted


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
    kinds = {item.kind.value for item in obligations}
    assert "entity" not in kinds and {"count", "attribute", "negative", "relation"} <= kinds
    assert all(item.atomic for item in obligations)
    for bad in (None, "{", "[]", json.dumps({"contract_version": "3"})):
        assert (
            _reply_obligations(
                original, bad, max_response_bytes=1_048_576, max_atomic_excerpt_units=4
            )
            == frozenset()
        )


def test_over_limit_items_oblige_a_same_kind_item_except_the_global_catch_all() -> None:
    # N2: only the over-limit `global` catch-all is exempt; a long negative, relation, event,
    # identity, count or attribute stays an obligation (not an exact-span one).
    for kind, deps in LONG_KINDS.items():
        items: list[Item] = [*LONG_ENTITIES, (LONG_PHRASE, kind, deps)]
        found = _reply_obligations(
            env(LONG_SENTENCE),
            json.dumps(wire(items)),
            max_response_bytes=1_048_576,
            max_atomic_excerpt_units=4,
        )
        assert [(o.kind.value, o.atomic) for o in found] == [(kind, False)], kind
    catch_all: list[Item] = [(LONG_PHRASE, "global", None)]
    assert not _reply_obligations(
        env(LONG_SENTENCE),
        json.dumps(wire(catch_all)),
        max_response_bytes=1_048_576,
        max_atomic_excerpt_units=4,
    )
    short_global: list[Item] = [("quietly", "global", None)]
    assert _reply_obligations(
        env(LONG_SENTENCE),
        json.dumps(wire(short_global)),
        max_response_bytes=1_048_576,
        max_atomic_excerpt_units=4,
    )


@given(st.sets(st.integers(min_value=0, max_value=len(VASE_ITEMS) - 1)))
@settings(max_examples=40, deadline=None)
def test_property_a_repair_is_trusted_only_when_it_keeps_every_obligation(
    removed: set[int],
) -> None:
    # Invariant: trusted(repaired) implies no obligation of the first reply is unmet by the repaired
    # items. The first reply leaves the shelf uncovered.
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
    unmet = _unmet_obligations(wanted, repaired.requirements)
    result, _provider = plan_with_repair(VASE, first, second)
    if _trusted(result.ledger):
        assert not unmet
    elif is_trusted(repaired):
        assert unmet
        assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
@pytest.mark.parametrize("form", sorted(REPAIR_FORMS))
def test_every_provider_repair_that_loses_a_requirement_is_not_trusted(
    provider: str, form: str
) -> None:
    # N1: decision 276 names no provider, so the Qwen repair is held to the first reply too.
    text, first, repaired = REPAIR_FORMS[form]
    assert blocking(text, first), "the first reply must be refused so both providers repair it"
    assert is_trusted(build(text, repaired))
    result, scripted = plan_with_repair(text, first, repaired, provider=provider)
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not _trusted(result.ledger) and dropped_code(result)
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_every_provider_repair_that_keeps_the_obligations_is_trusted(provider: str) -> None:
    fan = [*GREEN_BOWL_ITEMS, ("red", "attribute", [0]), ("green", "attribute", [0, 1])]
    fixed = [*GREEN_BOWL_ITEMS, ("red", "attribute", [0]), ("green", "attribute", [1])]
    result, scripted = plan_with_repair(GREEN_BOWL, fan, fixed, provider=provider)
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert _trusted(result.ledger) and not dropped_code(result)


@given(
    st.sets(st.integers(min_value=0, max_value=len(VASE_ITEMS) - 1)),
    st.sampled_from(sorted(PROVIDERS)),
)
@settings(max_examples=40, deadline=None)
def test_property_no_provider_repair_is_trusted_while_it_loses_an_obligation(
    removed: set[int], provider: str
) -> None:
    # The first reply is refused (fan-out), so every provider repairs it; the invariant is
    # the same for all of them.
    second = without(VASE_ITEMS, *{VASE_ITEMS[index][0] for index in removed})
    try:
        repaired = build(VASE, second)
    except (ValueError, ValidationError):
        return
    wanted = _reply_obligations(
        env(VASE),
        json.dumps(wire(VASE_FAN)),
        max_response_bytes=1_048_576,
        max_atomic_excerpt_units=4,
    )
    unmet = _unmet_obligations(wanted, repaired.requirements)
    result, _scripted = plan_with_repair(VASE, VASE_FAN, second, provider=provider)
    if _trusted(result.ledger):
        assert not unmet
    elif is_trusted(repaired):
        assert unmet
        assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


def test_repair_that_drops_a_long_negative_is_not_trusted() -> None:
    # N2, the Opus probe: the 5-unit negative was exempt because it exceeds the atomic limit.
    assert blocking(LONGNEG_TEXT, LONGNEG_FIRST) == []
    assert not is_trusted(build(LONGNEG_TEXT, LONGNEG_FIRST))
    assert is_trusted(build(LONGNEG_TEXT, LONGNEG_DROPPED))
    result, scripted = plan_with_repair(LONGNEG_TEXT, LONGNEG_FIRST, LONGNEG_DROPPED)
    assert len(scripted.calls) == 2
    assert not _trusted(result.ledger) and dropped_code(result)
    kinds = {item.kind.value for item in result.ledger.requirements}
    assert "negative" not in kinds and "entity" in kinds


def test_repair_that_splits_a_long_negative_keeps_it_and_is_trusted() -> None:
    assert is_trusted(build(LONGNEG_TEXT, LONGNEG_SPLIT))
    result, scripted = plan_with_repair(LONGNEG_TEXT, LONGNEG_FIRST, LONGNEG_SPLIT)
    assert len(scripted.calls) == 2
    assert _trusted(result.ledger) and not dropped_code(result)


def tagged(items: list[Item], tags: dict[int, str]) -> dict[str, Any]:
    """The wire reply for ``items`` with a change kind on the listed item indexes (R-259)."""

    body = wire(items)
    for index, tag in tags.items():
        body["requirements"][index]["change_kind"] = tag
    return body


def plan_with_tagged_repair(
    text: str, first: dict[str, Any], second: dict[str, Any], *, provider: str = "claude"
) -> Any:
    scripted = PROVIDERS[provider]([json.dumps(first), json.dumps(second)])
    work = invocation(raw=text, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    repair = 1 if provider == "claude" else 0
    result = asyncio.run(planner_service(scripted, repair=repair).plan(work))
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    return result


FAN_ITEMS: list[Item] = [
    *GREEN_BOWL_ITEMS,
    ("red", "attribute", [0]),
    ("green", "attribute", [0, 1]),
]
FIXED_ITEMS: list[Item] = [
    *GREEN_BOWL_ITEMS,
    ("red", "attribute", [0]),
    ("green", "attribute", [1]),
]
# Item 2 is the relation "beside"; the first reply gates it as a layout change.
RETAG_FIRST_TAGS = {2: "layout", 3: "attribute"}


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
@pytest.mark.parametrize("flipped", ["attribute", "text", "pose"])
def test_a_repair_that_moves_an_atomic_item_to_another_change_kind_is_not_trusted(
    provider: str, flipped: str
) -> None:
    # R-259: same kind, same span, different change kind: the kind the ceiling gates is gone.
    first = tagged(FAN_ITEMS, RETAG_FIRST_TAGS)
    repaired = tagged(FIXED_ITEMS, {2: flipped, 3: "attribute"})
    result = plan_with_tagged_repair(GREEN_BOWL, first, repaired, provider=provider)
    assert not _trusted(result.ledger) and dropped_code(result)
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_that_keeps_the_change_kinds_is_trusted(provider: str) -> None:
    first = tagged(FAN_ITEMS, RETAG_FIRST_TAGS)
    repaired = tagged(FIXED_ITEMS, RETAG_FIRST_TAGS)
    result = plan_with_tagged_repair(GREEN_BOWL, first, repaired, provider=provider)
    assert _trusted(result.ledger) and not dropped_code(result)
    assert {item.change_kind.value for item in result.ledger.requirements if item.change_kind} == {
        "layout",
        "attribute",
    }


def test_a_repair_that_drops_the_change_kind_of_a_tagged_item_is_not_trusted() -> None:
    first = tagged(FAN_ITEMS, RETAG_FIRST_TAGS)
    untagged = tagged(FIXED_ITEMS, {3: "attribute"})
    result = plan_with_tagged_repair(GREEN_BOWL, first, untagged)
    assert not _trusted(result.ledger) and dropped_code(result)


def test_a_repair_may_add_tags_the_first_reply_left_out() -> None:
    # An untagged item of the first reply binds nothing, so a schema repair that supplies the
    # tags is not a re-tag.
    first = tagged(FAN_ITEMS, {})
    repaired = tagged(FIXED_ITEMS, RETAG_FIRST_TAGS)
    result = plan_with_tagged_repair(GREEN_BOWL, first, repaired)
    assert _trusted(result.ledger) and not dropped_code(result)


@pytest.mark.parametrize("flipped", ["attribute", "background"])
def test_a_repair_that_moves_an_over_limit_item_to_another_change_kind_is_not_trusted(
    flipped: str,
) -> None:
    # The over-limit relation is held as a same-kind item inside its span; each split part
    # must carry the first reply's change kind.
    first = tagged([*LONG_ENTITIES, (LONG_PHRASE, "relation", [0, 1])], {2: "layout"})
    parts: list[Item] = [
        *LONG_ENTITIES,
        ("is lying down", "relation", [0, 1]),
        ("quietly on", "relation", [0, 1]),
    ]
    kept = plan_with_tagged_repair(LONG_SENTENCE, first, tagged(parts, {2: "layout", 3: "layout"}))
    assert _trusted(kept.ledger) and not dropped_code(kept)
    mixed = plan_with_tagged_repair(LONG_SENTENCE, first, tagged(parts, {2: "layout", 3: flipped}))
    assert not _trusted(mixed.ledger) and dropped_code(mixed)


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_that_re_tags_an_entity_is_not_trusted(provider: str) -> None:
    # Entities carry no obligation, but the change kind of the excerpt a first-reply entity
    # bound stays bound: "a green bowl" gated as an object add cannot come back as a colour edit.
    first = tagged(FAN_ITEMS, {1: "object_add", 2: "layout"})
    for flipped in ("attribute", "object_replace"):
        repaired = tagged(FIXED_ITEMS, {1: flipped, 2: "layout"})
        result = plan_with_tagged_repair(GREEN_BOWL, first, repaired, provider=provider)
        assert not _trusted(result.ledger) and dropped_code(result), flipped
    kept = plan_with_tagged_repair(
        GREEN_BOWL, first, tagged(FIXED_ITEMS, {1: "object_add", 2: "layout"}), provider=provider
    )
    assert _trusted(kept.ledger) and not dropped_code(kept)


def test_a_repair_that_re_splits_a_tagged_entity_keeps_its_change_kind_binding() -> None:
    first = tagged(FAN_ITEMS, {0: "object_add"})
    split: list[Item] = [
        ("A red", "entity", None),
        ("cup", "entity", None),
        ("a green bowl", "entity", None),
        ("beside", "relation", [1, 2]),
        ("red", "attribute", [1]),
        ("green", "attribute", [2]),
    ]
    same = plan_with_tagged_repair(GREEN_BOWL, first, tagged(split, {1: "object_add"}))
    other = plan_with_tagged_repair(GREEN_BOWL, first, tagged(split, {1: "style"}))
    assert not _trusted(other.ledger) and dropped_code(other)
    assert not dropped_code(same)


@pytest.mark.parametrize("kind", sorted(LONG_KINDS))
def test_long_non_global_item_must_survive_a_repair_as_the_same_kind(kind: str) -> None:
    # N2 siblings: a long relation, event, identity, count or attribute is held like the negative.
    deps = LONG_KINDS[kind]
    first: list[Item] = [*LONG_ENTITIES, (LONG_PHRASE, kind, deps)]
    split: list[Item] = [
        *LONG_ENTITIES,
        ("is lying down", kind, deps),
        ("quietly on", kind, deps),
    ]
    assert blocking(LONG_SENTENCE, first) == [] and not is_trusted(build(LONG_SENTENCE, first))
    assert is_trusted(build(LONG_SENTENCE, LONG_DROPPED))
    assert is_trusted(build(LONG_SENTENCE, split))
    result, _scripted = plan_with_repair(LONG_SENTENCE, first, LONG_DROPPED)
    assert not _trusted(result.ledger) and dropped_code(result)
    result, _scripted = plan_with_repair(LONG_SENTENCE, first, split)
    assert _trusted(result.ledger) and not dropped_code(result)


def test_long_item_repaired_into_a_different_kind_inside_its_span_is_not_trusted() -> None:
    # The kind must match: a long negative re-typed as a relation is a dropped negative.
    retyped: list[Item] = [
        *LONG_ENTITIES,
        ("is lying down", "relation", [0, 1]),
        ("quietly on", "relation", [0, 1]),
    ]
    first: list[Item] = [*LONG_ENTITIES, (LONG_PHRASE, "negative", [0, 1])]
    assert is_trusted(build(LONG_SENTENCE, retyped))
    result, _scripted = plan_with_repair(LONG_SENTENCE, first, retyped)
    assert not _trusted(result.ledger) and dropped_code(result)


def test_long_item_repaired_into_an_item_that_leaves_its_span_is_not_trusted() -> None:
    # "Inside its span" is containment, not overlap: a relation that starts at the end of the
    # long phrase and runs past it does not keep the long relation.
    first: list[Item] = [*LONG_ENTITIES, (LONG_PHRASE, "relation", [0, 1])]
    crossing: list[Item] = [
        ("A cat", "entity", None),
        ("is lying down quietly", "entity", None),
        ("on the mat", "relation", [0, 1]),
    ]
    assert is_trusted(build(LONG_SENTENCE, crossing))
    result, _scripted = plan_with_repair(LONG_SENTENCE, first, crossing)
    assert not _trusted(result.ledger) and dropped_code(result)


def test_repair_that_narrows_a_short_item_span_is_not_trusted() -> None:
    # A short item keeps its exact kind and span: splitting "vintage red" into two attributes
    # leaves every word covered but is not the item the first reply wrote.
    text = "Vintage red sports coupe parked beside a gate."
    first: list[Item] = [
        ("sports coupe", "entity", None),
        ("a gate", "entity", None),
        ("vintage red", "attribute", [0]),
        ("beside", "relation", [0, 1]),
    ]
    split: list[Item] = [
        ("sports coupe", "entity", None),
        ("a gate", "entity", None),
        ("vintage", "attribute", [0]),
        ("red", "attribute", [0]),
        ("parked", "attribute", [0]),
        ("beside", "relation", [0, 1]),
    ]
    assert not is_trusted(build(text, first))
    assert is_trusted(build(text, split))
    result, _scripted = plan_with_repair(text, first, split)
    assert not _trusted(result.ledger) and dropped_code(result)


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


def flag_negative(body: dict[str, Any], *, on: bool) -> dict[str, Any]:
    """The wire reply with the last item (VASE's "no water inside") flagged requested_edit."""

    item = body["requirements"][-1]
    assert item["kind"] == "negative"
    item["change_kind"] = "object_remove"
    if on:
        item["requested_edit"] = True
    return body


def plan_with_raw_repair(first: str, second: dict[str, Any], provider: str) -> Any:
    scripted = PROVIDERS[provider]([first, json.dumps(second)])
    work = invocation(raw=VASE, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    repair = 1 if provider == "claude" else 0
    result = asyncio.run(planner_service(scripted, repair=repair).plan(work))
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    return result


def flagged_pair(*, first_on: bool, second_on: bool) -> tuple[str, dict[str, Any]]:
    first = flag_negative(wire(VASE_FAN), on=first_on)
    second = flag_negative(wire(VASE_ITEMS), on=second_on)
    return json.dumps(first), second


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_cannot_turn_the_requested_edit_flag_on(provider: str) -> None:
    # F-REMOVAL pre-mortem 3.1: the first reply called the negative a plain absence; a repair that
    # flags it would launder a "no X" into an authorised removal.
    first, second = flagged_pair(first_on=False, second_on=True)
    result = plan_with_raw_repair(first, second, provider)
    assert not _trusted(result.ledger) and dropped_code(result)
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_cannot_turn_the_flag_on_after_an_unreadable_first_reply(provider: str) -> None:
    # The first reply binds nothing, so no flag can be kept: the cost is a review, never a grant.
    result = plan_with_raw_repair("{not json", flag_negative(wire(VASE_ITEMS), on=True), provider)
    assert not _trusted(result.ledger) and dropped_code(result)


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_that_keeps_the_requested_edit_flag_is_trusted(provider: str) -> None:
    first, second = flagged_pair(first_on=True, second_on=True)
    result = plan_with_raw_repair(first, second, provider)
    assert _trusted(result.ledger) and not dropped_code(result)
    negatives = [item for item in result.ledger.requirements if item.kind.value == "negative"]
    assert [item.requested_edit for item in negatives] == [True]


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_that_drops_the_requested_edit_flag_is_not_trusted(provider: str) -> None:
    # Pre-mortem 3.2: dropping the flag also drops the change kind the first reply bound.
    first, second = flagged_pair(first_on=True, second_on=False)
    result = plan_with_raw_repair(first, second, provider)
    assert not _trusted(result.ledger) and dropped_code(result)


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_that_leaves_the_negative_unflagged_stays_unflagged_and_trusted(
    provider: str,
) -> None:
    first, second = flagged_pair(first_on=False, second_on=False)
    result = plan_with_raw_repair(first, second, provider)
    assert _trusted(result.ledger) and not dropped_code(result)
    assert not any(item.requested_edit for item in result.ledger.requirements)


def flag_last(body: dict[str, Any], count: int) -> dict[str, Any]:
    for entry in body["requirements"][-count:]:
        assert entry["kind"] == "negative"
        entry["change_kind"] = "object_remove"
        entry["requested_edit"] = True
    return body


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_a_repair_cannot_flag_a_span_broader_than_the_first_replys(provider: str) -> None:
    # QA F2: the first reply flagged "no water"; the repair keeps it and also flags the wider
    # "no water inside", which overlaps the flagged span but is not inside it.
    first_items = [*VASE_FAN[:-1], ("no water", "negative", [0])]
    first = json.dumps(flag_last(wire(first_items), 1))
    both = [*VASE_ITEMS, ("no water", "negative", [0])]
    wider = flag_last(wire(both), 2)
    result = plan_with_raw_repair(first, wider, provider)
    assert not _trusted(result.ledger) and dropped_code(result)
    # Control: the same repair without the wider flag is not held (the merged-VLM suite covers
    # a repair that flags a span inside the first reply's).
    kept = flag_last(wire([*VASE_ITEMS, ("no water", "negative", [0])]), 2)
    kept["requirements"][-2].pop("requested_edit")
    kept["requirements"][-2].pop("change_kind")
    assert _trusted(plan_with_raw_repair(first, kept, provider).ledger)


class RecordingProvider(ScriptedProvider):
    """Scripted provider that notes which attempts were handed an earlier reply."""

    def __init__(self, kind: PlannerProviderKind, outputs: list[Any]) -> None:
        super().__init__(kind, outputs)
        self.shown_previous: list[tuple[PlannerAttemptKind, bool]] = []

    async def complete(self, **kwargs: Any) -> Any:
        prompt = kwargs["prompt"]
        shown = "previous_output_as_untrusted_json_string" in prompt.user_text
        self.shown_previous.append((kwargs["attempt"], shown))
        return await super().complete(**kwargs)


def test_only_a_repair_is_shown_the_previous_reply() -> None:
    # Sweep of second-reply paths (F-REMOVAL): the local re-evaluation and the cloud fallback are
    # independent readings that never receive the earlier reply, so only a REPAIR can amend one,
    # and every repair goes through the shared flag hold.
    failed = PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    qwen = RecordingProvider(PlannerProviderKind.LOCAL, [failed, valid_payload(bad_source=True)])
    fallback = RecordingProvider(PlannerProviderKind.GEMINI, [valid_payload()])
    service = make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=qwen,
        fallback=fallback,
        fallback_enabled=True,
        primary_repair_attempts=0,
        max_attempts=4,
    )

    asyncio.run(service.plan(plain_invocation(allow_cloud=True)))

    assert qwen.shown_previous == [
        (PlannerAttemptKind.NORMAL, False),
        (PlannerAttemptKind.REEVALUATION, False),
    ]
    assert fallback.shown_previous == [(PlannerAttemptKind.FALLBACK, False)]
    repaired = RecordingProvider(
        PlannerProviderKind.LOCAL, [valid_payload(bad_source=True), valid_payload()]
    )
    service = make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=repaired,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    asyncio.run(service.plan(plain_invocation()))
    assert repaired.shown_previous == [
        (PlannerAttemptKind.NORMAL, False),
        (PlannerAttemptKind.REPAIR, True),
    ]


def test_the_requested_edit_flag_does_not_leak_across_segments() -> None:
    # Pre-mortem 2.4: each negative carries its own flag; a flagged one in segment 0 leaves the
    # plain "no X" of segment 1 unflagged.
    text = "A cat, remove the hat. A dog, no collar."
    body = {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "A cat"},
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "remove the hat",
                "change_kind": "object_remove",
                "requested_edit": True,
            },
            {"segment": 1, "kind": "entity", "excerpt": "A dog"},
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": "no collar",
                "change_kind": "object_remove",
            },
        ],
    }
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=env(text),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(body),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
    )
    flags = {item.text: (item.requested_edit, item.change_kind) for item in ledger.requirements}
    assert flags["remove the hat"][0] is True and flags["no collar"] == (False, None)
