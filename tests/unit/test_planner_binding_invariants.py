"""R-261: model declarations determine binding; repairs retain exact evidence."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.claude_requirement_provider import claude_planner_descriptor
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import (
    PLANNER_ILLUSTRATIONS,
    PlannerAttemptKind,
    PlannerProviderError,
    PlannerProviderKind,
    _reply_obligations,
    _trusted,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import current_planner_reply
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
    planner_service,
    wire,
)
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload
from tests.unit.test_requirement_planner import invocation as plain_invocation
from tests.unit.test_typed_negative_scope import bind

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


@pytest.mark.parametrize("index", [0, 1], ids=["vase", "cat-chair"])
def test_every_prompt_illustration_is_a_trusted_ledger(index: int) -> None:
    # F1: the examples shown to the model must satisfy the contract they teach.
    _segment, sentence, _items = PLANNER_ILLUSTRATIONS[index]
    items = [
        (excerpt, kind, None if depends is None else list(depends))
        for excerpt, kind, depends in _items
    ]
    assert blocking(sentence, items) == []
    assert is_trusted(bind(sentence, RequirementPlannerPayload.model_validate(typed_wire(items))))


def test_prompt_illustrations_state_their_own_indexes() -> None:
    assert [item[1] for item in PLANNER_ILLUSTRATIONS] == [VASE, CAT_CHAIR]
    prompt = render_requirement_planner_prompt(
        invocation(),
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
    )
    text = prompt.system_text
    assert '""' not in text
    # b1fix (V34) paid for its clauses by no longer repeating an entity's own position: the items
    # are listed "in order", so an entity's index is its place in the list, and a dependent states
    # the indexes it describes. Pin both halves: the listed order is the index order, and every
    # dependent target is an entity at that index.
    assert "Illustrations, not to copy (in order):" in text
    for segment, _sentence, items in PLANNER_ILLUSTRATIONS:
        listing = "; ".join(
            f'"{excerpt}" {kind}'
            + ("" if depends is None else " [" + ",".join(map(str, depends)) + "]")
            + (f" target {depends[-1]}" if kind == "negative" and depends else "")
            for excerpt, kind, depends in items
        )
        assert f" gives {listing}." in text, segment
        for excerpt, kind, depends in items:
            if depends is None:
                assert not re.search(rf'"{re.escape(excerpt)}" {kind} \d', text)
                continue
            assert all(items[target][1] == "entity" for target in depends)
    # The shelf is entity 5 (its place in the list) and the relation names it, the defect of the
    # first attempt.
    assert PLANNER_ILLUSTRATIONS[0][2][5][:2] == ("a stone shelf", "entity")
    assert '"a stone shelf" entity; "on a stone shelf" relation [0,5]' in text


def test_illustration_sentences_are_not_registered_probe_prompts() -> None:

    # Closed task records moved to the archive; the prompts are registered there.
    archive = ROOT / "tasks" / "archive" / "closed-20261231"
    registered = [*(ROOT / "tasks").glob("*.md"), *archive.glob("*.md")]
    assert any(path.parent == archive for path in registered)
    for path in registered:
        if path.name.startswith("R3_PLANNER_CONTRACT"):
            continue
        body = path.read_text(encoding="utf-8")
        assert all(sentence not in body for _s, sentence, _i in PLANNER_ILLUSTRATIONS)


def test_primary_repair_attempts_is_a_required_keyword() -> None:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    with pytest.raises(TypeError, match="primary_repair_attempts"):
        make_requirement_planner_service(  # type: ignore[call-arg]
            qwen=provider,
            include_source_image=False,
            timeout_seconds=30.0,
        )


def claude_provider(replies: list[str]) -> Any:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, replies)
    provider.descriptor = claude_planner_descriptor("claude-haiku-5-5")
    return provider


def qwen_provider(replies: list[str]) -> Any:
    return ScriptedProvider(PlannerProviderKind.LOCAL, replies)


PROVIDERS = {"claude": claude_provider, "qwen": qwen_provider}
VASE_FAN = [*VASE_ITEMS[:-1], ("water", "entity", None), ("no water inside", "negative", [0, 10])]


def typed_wire(items: list[Item]) -> dict[str, Any]:
    """In these fixtures the explicit excluded item is listed last among participants."""
    body = current_planner_reply(wire(items))
    for row in body["requirements"]:
        if row["kind"] == "negative":
            row["negative_target"] = row["depends_on"][-1]
    return body


def dropped_code(result: Any) -> bool:
    return bool(
        {"planner_repair_dropped_requirement", "planner_repair_changed_negative_scope"}
        & {d.code for d in result.ledger.diagnostics}
    )


def flag_negative(body: dict[str, Any], *, on: bool) -> dict[str, Any]:
    """The wire reply with the last item (VASE's "no water inside") flagged requested_edit."""

    item = body["requirements"][-1]
    assert item["kind"] == "negative"
    item["change_kind"] = "object_remove"
    if on:
        item["requested_edit"] = True
    return body


def plan_with_raw_repair(first: str, second: dict[str, Any], provider: str) -> Any:
    try:
        first_body = json.loads(first)
    except ValueError:
        pass
    else:
        # Labelled double: the first model explicitly reports incomplete coverage.
        first_body["coverage_complete"] = False
        first = json.dumps(first_body)
    scripted = PROVIDERS[provider]([first, json.dumps(second)])
    work = invocation(raw=VASE, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    repair = 1 if provider == "claude" else 0
    result = asyncio.run(planner_service(scripted, repair=repair).plan(work))
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    return result


def flagged_pair(*, first_on: bool, second_on: bool) -> tuple[str, dict[str, Any]]:
    first = flag_negative(typed_wire(VASE_FAN), on=first_on)
    second = flag_negative(typed_wire(VASE_FAN), on=second_on)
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
    # Recovery can run, but the first reply established no edit authority.
    result = plan_with_raw_repair(
        "{not json", flag_negative(typed_wire(VASE_FAN), on=True), provider
    )
    assert not _trusted(result.ledger)
    assert "planner_repair_changed_negative_scope" in {d.code for d in result.ledger.diagnostics}
    assert result.ledger.planner_attempts[-1].negative_repair_baseline == "absent"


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
    first_items = [*VASE_FAN[:-1], ("no water", "negative", [0, 10])]
    first = json.dumps(flag_last(typed_wire(first_items), 1))
    both = [*VASE_FAN, ("no water", "negative", [0, 10])]
    wider = flag_last(typed_wire(both), 2)
    result = plan_with_raw_repair(first, wider, provider)
    assert not _trusted(result.ledger)
    if provider == "claude":
        first_attempt, repair = result.ledger.planner_attempts
        assert first_attempt.detail is not None and repair.detail is not None
        assert "binding_negative_scope" in {issue.code for issue in repair.detail.issues}
        assert "planner_repair_untrusted" in {d.code for d in result.ledger.diagnostics}
        assert sum(item.requested_edit for item in first_attempt.detail.items) == 1
        assert sum(item.requested_edit for item in repair.detail.items) == 2
    else:
        assert "planner_binding_negative_scope" in {d.code for d in result.ledger.diagnostics}
    kept = flag_last(typed_wire(first_items), 1)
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
    # Sweep of second-reply paths (F-REMOVAL): the local re-evaluation is an independent reading
    # that never receives the earlier reply, so only a REPAIR can amend one, and every repair goes
    # through the shared flag hold. There is no second provider (decision 1011).
    failed = PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    qwen = RecordingProvider(PlannerProviderKind.LOCAL, [failed, valid_payload(bad_source=True)])
    service = make_requirement_planner_service(
        include_source_image=False,
        qwen=qwen,
        primary_repair_attempts=0,
        max_attempts=4,
    )

    asyncio.run(service.plan(plain_invocation(allow_cloud=True)))

    assert qwen.shown_previous == [
        (PlannerAttemptKind.NORMAL, False),
        (PlannerAttemptKind.REEVALUATION, False),
    ]
    repaired = RecordingProvider(
        PlannerProviderKind.LOCAL, [valid_payload(bad_source=True), valid_payload()]
    )
    service = make_requirement_planner_service(
        include_source_image=False,
        qwen=repaired,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    asyncio.run(service.plan(plain_invocation()))
    assert repaired.shown_previous == [
        (PlannerAttemptKind.NORMAL, False),
        (PlannerAttemptKind.REPAIR, True),
    ]


@pytest.mark.parametrize(
    "kind", ["attribute", "count", "identity", "negative", "relation", "event"]
)
@given(st.sets(st.integers(min_value=0, max_value=2), min_size=1, max_size=3))
def test_model_declared_dependencies_are_not_inferred_from_prose(
    kind: str, targets: set[int]
) -> None:
    items: list[Item] = [*CUP_ENTITIES, ("red cup", kind, sorted(targets))]
    if kind == "negative" and 0 not in targets:
        # Predicate scope requires the contained cup to be an explicit participant.
        assert blocking(CUPS, items) == ["binding_negative_scope"]
        assert not is_trusted(build(CUPS, items))
        return
    assert blocking(CUPS, items) == []
    ledger = build(CUPS, items)
    assert is_trusted(ledger)
    subject = next(
        item for item in ledger.requirements if item.kind.value == kind and item.text == "red cup"
    )
    assert len(subject.depends_on) == len(targets)


@pytest.mark.parametrize("inner", ["PETS", "ALLOWED", "today", "NO PETS"])
def test_identity_overlap_does_not_override_explicit_model_kinds(inner: str) -> None:
    text = 'A banner reading "NO PETS ALLOWED today".'
    items: list[Item] = [
        ("A banner", "entity", None),
        ("NO PETS ALLOWED today", "identity", [0]),
        (inner, "entity", None),
    ]
    assert is_trusted(build(text, items))


def test_missing_or_false_atomicity_is_review_without_width_measurements() -> None:
    text = "A cat is lying down quietly on the mat."
    body = wire(
        [
            ("A cat", "entity", None),
            ("is lying down quietly on", "event", [0]),
            ("the mat", "entity", None),
        ]
    )
    for atomic in (None, False):
        body["requirements"][1]["atomic"] = atomic
        payload = RequirementPlannerPayload.model_validate(body)
        ledger = ledger_from_planner_payload(
            original=env(text),
            enhanced=None,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id="qwen-requirement-planner",
            attempts=(),
            edit_instruction=False,
            order_verdicts=None,
        )
        assert not is_trusted(ledger)
    body["requirements"][1]["atomic"] = True
    assert is_trusted(
        build(
            text,
            [
                ("A cat", "entity", None),
                ("is lying down quietly on", "event", [0]),
                ("the mat", "entity", None),
            ],
        )
    )


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
@pytest.mark.parametrize("mutate", ["drop", "drop_entity", "retype", "respan", "retag", "keep"])
def test_repair_preserves_exact_model_obligations(provider: str, mutate: str) -> None:
    text = "red cup and plate"
    first = typed_wire(
        [("cup", "entity", None), ("plate", "entity", None), ("red", "attribute", [0])]
    )
    first["coverage_complete"] = False
    first["requirements"][2]["change_kind"] = "attribute"
    second = json.loads(json.dumps(first))
    second["coverage_complete"] = True
    if mutate == "drop":
        second["requirements"].pop()
    elif mutate == "drop_entity":
        second["requirements"].pop(1)
    elif mutate == "retype":
        second["requirements"][2]["kind"] = "identity"
    elif mutate == "respan":
        second["requirements"][2]["excerpt"] = "red cup"
    elif mutate == "retag":
        second["requirements"][2]["change_kind"] = "text"
    scripted = PROVIDERS[provider]([json.dumps(first), json.dumps(second)])
    work = invocation(raw=text, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(
        planner_service(scripted, repair=1 if provider == "claude" else 0).plan(work)
    )
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert _trusted(result.ledger) is (mutate == "keep")
    assert dropped_code(result) is (mutate != "keep")


def test_non_atomic_global_is_still_a_bound_repair_obligation() -> None:
    body = wire([("red cup", "global", [])])
    body["requirements"][0]["atomic"] = False
    obligations = _reply_obligations(
        env("red cup"), json.dumps(body), max_response_bytes=1_048_576, wire_revision="v15"
    )
    assert [(item.kind.value, item.atomic) for item in obligations] == [("global", False)]


def test_unreadable_reply_provides_no_repair_obligations() -> None:
    for bad in (None, "{", "[]", json.dumps({"contract_version": "3"})):
        assert (
            _reply_obligations(env(VASE), bad, max_response_bytes=1_048_576, wire_revision="v15")
            == frozenset()
        )
