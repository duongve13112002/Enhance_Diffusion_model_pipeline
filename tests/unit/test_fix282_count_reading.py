"""Decision 282d: placement reads the count in any language from the model's reply.

Every placement reply here is a labelled CPU double of the placement VLM; nothing here is
live VLM, SAM or editor evidence.
"""

from __future__ import annotations

import json
from dataclasses import replace
from functools import cache
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import CountForm, CountReading, objects_to_add, reading_supported
from image_correction.automatic_placement import (
    AUTOMATIC_ADD_REASONS,
    REASON_COUNT_MISMATCH,
    REASON_COUNT_UNESTABLISHED,
    REASON_NOTHING_TO_ADD,
    REASON_ORDINAL_COUNT_MISMATCH,
    REASON_PROPOSAL_INVALID,
    AutomaticPlacementError,
    derive_selection,
    planning_inputs,
)
from image_correction.config import (
    AutomaticAddSettings,
    PostEditVerificationSettings,
    PostEditVerifier,
)
from image_correction.observation_audit import (
    PLACEMENT_REVISION,
    PlacementCode,
    PlacementLimits,
    parse_placement_reply,
    placement_proposal_groups,
    placement_schema,
    render_placement_prompt,
    validate_placement,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_runtime import (
    _automatic_add_on,
    placement_limits_from_settings,
)
from tests.unit import test_missing_object_placement as c2
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, PlacementFixture, placement_fixture

READING = replace(
    c2.LIMITS,
    max_placements_per_audit=1,
    ordinal_requests=True,
    automatic=True,
)
HUMAN_F4 = replace(READING, ordinal_requests=False, automatic=False)
AUTOMATIC = AutomaticAddSettings(
    enabled=True,
    min_area_fraction=0.002,
    max_area_fraction=0.25,
    min_aspect=0.25,
    max_aspect=4.0,
    ordinal_requests=True,
    multi_kind_mode="one_pass",
    review_page_enabled=True,
    review_page_name="add-review.html",
    # R-255: the placement keys are declared (the boxes path of the committed profiles).
    placement_mode="boxes",
    placement_fallback="primary_only",
    placement_mode_by_route={},
    editor_placed=None,
    # Decision 502: the independent post-edit verifier list (not read by selection).
    post_edit_verification=PostEditVerificationSettings(
        pass_policy="independent",
        verifiers=(PostEditVerifier(provider_id="claude", model_id="claude-haiku-5-5"),),
        not_applicable_kinds=("global",),
    ),
)


def plan_for(
    items: list[tuple[str, str]],
    target: str,
    *,
    limits: PlacementLimits = READING,
    add: tuple[int, ...] = (0,),
    relations: dict[int, tuple[str, int]] | None = None,
    prompt: str | None = None,
) -> tuple[str, RequirementLedger, Any]:
    prompt = " ".join(text for _, text in items) if prompt is None else prompt
    ledger = c2.make_ledger(prompt, items, max_excerpt_units=16, relations=relations)
    pairs = [
        c2.MISSING if index in add else c2.ABSENT if kind == "negative" else c2.SAT
        for index, (kind, _) in enumerate(items)
    ]
    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=c2.verdicts(*pairs),
        proposals={index: c2.add(target) for index in add},
        policy=c2.approved(placement_approval="review_required"),
        limits=limits,
    )
    return prompt, ledger, plan


def reading_reply(
    form: str, value: int, span: str, *, target: str, visible: int = 0, new: int = 1
) -> dict[str, Any]:
    return {
        "object": target,
        "count_form": form,
        "count_value": value,
        "count_span": span,
        "visible_count": visible,
        "existing_boxes": [[i * 80, 0, i * 80 + 70, 70] for i in range(visible)],
        "scene_objects": [],
        "new_boxes": [[100 + i * 110, 400, 200 + i * 110, 500] for i in range(new)],
        "status": "proposed",
    }


def reply_without_reading(total: int, *, target: str) -> dict[str, Any]:
    reply = reading_reply("delta", total, "unused", target=target, new=total)
    for key in ("count_form", "count_value", "count_span"):
        del reply[key]
    return {"required_total": total, **reply}


def decide(
    text: str,
    target: str,
    reply: dict[str, Any],
    *,
    limits: PlacementLimits = READING,
    original_prompt: str = "",
) -> PlacementCode | None:
    prompt, ledger, plan = plan_for([("entity", text)], target, limits=limits)
    (group,) = plan.groups
    parsed = parse_placement_reply(ledger, group, limits, reply)
    supplied = prompt if original_prompt == "" else original_prompt
    return validate_placement(ledger, group, parsed, limits, original_prompt=supplied).code


# Pre-mortem class "Unicode/spelling": the count is read in the prompt's own language and
# numeral system, never through the closed English grammar.
@pytest.mark.parametrize(
    ("text", "target", "form", "value", "span", "visible", "new"),
    [
        ("thêm 3 cái cốc", "cốc", "delta", 3, "3 cái cốc", 1, 3),
        ("thêm ba cái cốc", "cốc", "unquantified", 3, "ba cái cốc", 2, 3),
        ("桌上要有三个杯子", "杯子", "total", 3, "三个杯子", 1, 2),
        ("أضف ٣ أكواب", "أكواب", "delta", 3, "٣ أكواب", 0, 3),
        ("füge zwei Tassen hinzu", "tassen", "unquantified", 2, "zwei Tassen", 0, 2),
        ("thêm vài cái cốc", "cốc", "unquantified", 2, "vài cái cốc", 0, 2),
        ("a second mug", "mug", "ordinal", 2, "a second mug", 1, 1),
        ("add 3 mugs", "mugs", "delta", 3, "3 mugs", 4, 3),
        ("make it 3 mugs", "mugs", "total", 3, "3 mugs", 1, 2),
    ],
)
def test_a_cross_checked_reading_decides_how_many_to_add(
    text: str, target: str, form: str, value: int, span: str, visible: int, new: int
) -> None:
    reply = reading_reply(form, value, span, target=target, visible=visible, new=new)
    assert decide(text, target, reply) is None
    wrong = reading_reply(form, value, span, target=target, visible=visible, new=new + 1)
    assert decide(text, target, wrong) is PlacementCode.COUNT_INCONSISTENT


# Pre-mortem class "negation/quantity": a reading the prompt does not support never counts.
@pytest.mark.parametrize(
    ("text", "target", "form", "value", "span"),
    [
        ("thêm 3 cái cốc", "cốc", "delta", 3, "4 cái cốc"),
        ("thêm 3 cái cốc", "cốc", "delta", 3, "3 cái cốc nữa"),
    ],
)
def test_an_unsupported_reading_is_count_unestablished(
    text: str, target: str, form: str, value: int, span: str
) -> None:
    # The quote is not an exact NFC substring of the prompt: still refused (decision 631).
    reply = reading_reply(form, value, span, target=target, new=value)
    assert decide(text, target, reply) is PlacementCode.COUNT_UNESTABLISHED


@pytest.mark.parametrize(
    ("text", "target", "form", "value", "span"),
    [
        ("thêm 3 cái cốc", "cốc", "delta", 2, "3 cái cốc"),
        ("أضف ٣ أكواب", "أكواب", "delta", 4, "٣ أكواب"),
        ("桌上要有三个杯子", "杯子", "total", 2, "三个杯子"),
        ("add 2 or 3 mugs", "mugs", "delta", 2, "2 or 3 mugs"),
        ("add 12 mugs", "mugs", "delta", 2, "2 mugs"),
        ("再加十一个杯子", "杯子", "delta", 1, "一个杯子"),
        ("أضف ١٣ أكواب", "أكواب", "delta", 3, "٣ أكواب"),
    ],
)
def test_a_value_that_differs_from_the_numeral_in_its_quote_is_the_models_reading(
    text: str, target: str, form: str, value: int, span: str
) -> None:
    # Accepted risk under decision 630: the value is the model's reading; no rule-based numeral
    # parse. ``cbebd5be`` retired the F1/F2 rules (a digit or number word in the quote, a quote
    # starting inside a numeral token), so ``reading_supported`` checks only the structure and the
    # exact NFC quote. The job then ends at the box-count check (a wrong number of boxes is
    # COUNT_INCONSISTENT) and at the result verification; a reading the model cannot make ends
    # unverified or in review.
    right = reading_reply(form, value, span, target=target, new=value)
    assert decide(text, target, right) is None
    wrong = reading_reply(form, value, span, target=target, new=value + 1)
    assert decide(text, target, wrong) is PlacementCode.COUNT_INCONSISTENT


# ``cbebd5be`` / decisions 630-631 retired the F1/F2 numeral rules: ``reading_supported`` checks
# the structure and that the quote is an exact NFC substring of the prompt, and does not read the
# numeral or number word in it. The count is the model's reading; these quotes agree with the
# stated value, so the structural check accepts them. The job then ends at the box-count check
# below (a wrong number of boxes is COUNT_INCONSISTENT), the verifier and, when the model cannot
# read the prompt, unverified/review (decision 630).
@pytest.mark.parametrize(
    ("text", "target", "form", "value", "span"),
    [
        ("thêm 3 cái cốc", "cốc", "unquantified", 3, "3 cái cốc"),
        ("add ③ mugs", "mugs", "delta", 3, "③ mugs"),
        ("thêm ba cái cốc", "cốc", "delta", 3, "ba cái cốc"),
        ("füge zwei Tassen hinzu", "tassen", "total", 2, "zwei Tassen"),
        ("add three mugs", "mugs", "delta", 3, "three mugs"),
    ],
)
def test_a_consistent_reading_with_an_exact_quote_is_structurally_accepted(
    text: str, target: str, form: str, value: int, span: str
) -> None:
    right = reading_reply(form, value, span, target=target, new=value)
    assert decide(text, target, right) is None
    wrong = reading_reply(form, value, span, target=target, new=value + 1)
    assert decide(text, target, wrong) is PlacementCode.COUNT_INCONSISTENT


def test_without_the_original_prompt_no_reading_is_trusted() -> None:
    reply = reading_reply("delta", 2, "2 mugs", target="mugs", new=2)
    assert decide("add 2 mugs", "mugs", reply) is None
    assert (
        decide("add 2 mugs", "mugs", reply, original_prompt="add 3 mugs")
        is PlacementCode.COUNT_UNESTABLISHED
    )


# Decision 282e: an ordinal adds the n-th instance only; one already there adds nothing.
@pytest.mark.parametrize(
    ("visible", "new", "expected"),
    [
        (1, 1, None),
        (2, 0, PlacementCode.NOTHING_TO_ADD),
        (5, 0, PlacementCode.NOTHING_TO_ADD),
        (0, 1, PlacementCode.COUNT_INCONSISTENT),
        (0, 2, PlacementCode.COUNT_INCONSISTENT),
    ],
)
def test_ordinal_reading_adds_one_nothing_or_routes_to_review(
    visible: int, new: int, expected: PlacementCode | None
) -> None:
    reply = reading_reply("ordinal", 2, "a second mug", target="mug", visible=visible, new=new)
    assert decide("a second mug", "mug", reply) is expected


def test_total_already_met_is_review_not_a_silent_no_op() -> None:
    reply = reading_reply("total", 2, "2 mugs", target="mugs", visible=2, new=0)
    assert decide("make it 2 mugs", "mugs", reply) is PlacementCode.COUNT_INCONSISTENT


def test_listed_existing_boxes_must_match_the_visible_count() -> None:
    reply = reading_reply("delta", 1, "1 mug", target="mug", visible=1)
    reply["existing_boxes"] = []
    assert decide("add 1 mug", "mug", reply) is PlacementCode.COUNT_INCONSISTENT


def test_ordinal_form_exists_only_where_ordinal_requests_are_enabled() -> None:
    no_ordinal = replace(READING, ordinal_requests=False)
    prompt, ledger, plan = plan_for([("entity", "a second mug")], "mug", limits=no_ordinal)
    (group,) = plan.groups
    schema = placement_schema(ledger, group, no_ordinal)
    assert schema["properties"]["count_form"]["enum"] == ["delta", "total", "unquantified"]
    reply = reading_reply("ordinal", 2, "a second mug", target="mug", visible=1)
    with pytest.raises(ValidationError):
        parse_placement_reply(ledger, group, no_ordinal, reply)
    # A reply built around the parser still cannot carry a disabled form.
    parsed = parse_placement_reply(
        ledger, group, no_ordinal, reading_reply("delta", 2, "a second mug", target="mug")
    )
    forged = replace(parsed, reading=CountReading(CountForm.ORDINAL, 2, "a second mug"))
    decision = validate_placement(ledger, group, forged, no_ordinal, original_prompt=prompt)
    assert decision.code is PlacementCode.COUNT_UNESTABLISHED


def test_reading_schema_and_prompt_replace_the_trusted_total() -> None:
    prompt, ledger, plan = plan_for([("entity", "thêm 3 cái cốc")], "cốc")
    (group,) = plan.groups
    assert group.relation is None
    schema = placement_schema(ledger, group, READING)
    properties = schema["properties"]
    assert "required_total" not in properties and "required_total" not in schema["required"]
    assert properties["count_form"]["enum"] == ["delta", "total", "unquantified", "ordinal"]
    assert properties["count_value"]["minimum"] == 1
    assert {"count_form", "count_value", "count_span"} <= set(schema["required"])
    rendered, rendered_schema = render_placement_prompt(
        ledger=ledger,
        verdicts=c2.verdicts(c2.MISSING),
        proposals={0: c2.add("cốc")},
        group=group,
        limits=READING,
        original_prompt=prompt,
        source=c2._manifest(),
    )
    payload = json.loads(rendered.user_text)
    assert rendered_schema == schema
    assert payload["protocol_revision"] == PLACEMENT_REVISION
    assert payload["original_prompt"] == prompt and "required_total" not in payload
    assert "count_span" in rendered.system_text
    # A reply without a reading (the retired ``required_total`` shape) is a schema failure.
    with pytest.raises(ValidationError):
        parse_placement_reply(ledger, group, READING, reply_without_reading(1, target="cốc"))


def test_the_human_path_reads_the_same_reply_and_never_chunks_or_batches() -> None:
    prompt, ledger, plan = plan_for([("entity", "add 2 mugs")], "mugs", limits=HUMAN_F4)
    (group,) = plan.groups
    reply = parse_placement_reply(
        ledger, group, HUMAN_F4, reading_reply("delta", 2, "2 mugs", target="mugs", new=2)
    )
    assert validate_placement(ledger, group, reply, HUMAN_F4, original_prompt=prompt).code is None
    # No original prompt, no trusted reading, on the human path as on the automatic one.
    assert validate_placement(ledger, group, reply, HUMAN_F4, original_prompt="").code is (
        PlacementCode.COUNT_UNESTABLISHED
    )


# Pre-mortem class "identity/binding": the reading binder only refuses; it never invents an
# owner, a relation or an anchor the requirement text does not carry.
def test_reading_binder_binds_the_models_target_label_without_text_overlap() -> None:
    # ``cbebd5be`` / decisions 630-631 (``observation_audit.py:1846``): the group is the model's
    # proposal by exact NFC label, never a match against prompt prose, so a label the requirement
    # text does not contain still binds. A wrong label ends at the placement reply and the
    # requirement verification, not at a text-overlap rule.
    _, _, plan = plan_for([("entity", "thêm ba con mèo")], "chó")
    (group,) = plan.groups
    assert group.target == "chó" and group.indices == (0,) and not plan.failures
    _, _, plan = plan_for([("entity", "thêm ba con mèo")], "mèo\u0000")
    assert not plan.groups and plan.failures[0] is PlacementCode.TARGET_UNBOUND


@pytest.mark.parametrize(
    ("items", "target"),
    [
        ([("entity", "thêm hai con chó"), ("negative", "không có chó đen")], "chó"),
        ([("entity", "再加两只狗"), ("negative", "不要狗")], "狗"),
        ([("entity", "add two dogs"), ("negative", "no dogs")], "dogs"),
    ],
)
def test_reading_binder_hands_every_negation_to_the_model_as_forbidden(
    items: list[tuple[str, str]], target: str
) -> None:
    # ``cbebd5be`` / decisions 630-631: the binder no longer matches the target against a
    # negative's text. Every negative requirement travels as forbidden context, the model reports
    # a conflict (``forbidden_conflict``, refused as CONFLICTS_WITH_NEGATION at
    # ``observation_audit.py:2640``) and the negative is verified on the result.
    _, _, plan = plan_for(items, target)
    (group,) = plan.groups
    assert group.forbidden_indices == (1,) and not plan.failures


@pytest.mark.parametrize(
    ("prompt", "anchor", "target", "relation"),
    [
        ("a cup on the table", "the table", "cup", "on"),
        ("một cái cốc trên bàn", "bàn", "cốc", "on"),
        ("杯子在桌子左边", "桌子", "杯子", "left of"),
    ],
    ids=["en", "vi", "zh"],
)
def test_a_relation_binds_through_the_checked_fields_in_any_language(
    prompt: str, anchor: str, target: str, relation: str
) -> None:
    # The ledger orders by position: the relation sentence (index 0) precedes the entity inside it.
    items = [("entity", anchor), ("relation", prompt)]
    _, _, plan = plan_for(items, target, add=(0,), relations={1: (relation, 0)}, prompt=prompt)
    (group,) = plan.groups
    assert (group.relation, group.anchor_name) == (relation, anchor)


def test_a_relation_that_cannot_be_bound_refuses_with_its_reason() -> None:
    prompt = "một cái cốc trên bàn"
    items = [("entity", "bàn"), ("relation", prompt)]
    # No checked reading at all (a ledger without the language record): never skipped silently.
    _, _, plan = plan_for(items, "cốc", add=(0,), prompt=prompt)
    assert not plan.groups and plan.failures == {0: PlacementCode.RELATION_UNESTABLISHED}
    # The model said none of the closed values fits.
    _, _, plan = plan_for(items, "cốc", add=(0,), relations={1: ("other", 0)}, prompt=prompt)
    assert plan.failures == {0: PlacementCode.RELATION_UNSUPPORTED}
    # The target as the relation's anchor is refused, never re-read as its subject. The group
    # holds the requirements the model proposed (``cbebd5be``: no text-overlap pull-in), so the
    # anchor is refused when the proposal itself carries the anchor's requirement.
    english = [("entity", "the table"), ("relation", "a cup on the table")]
    _, _, plan = plan_for(
        english, "table", add=(0, 1), relations={1: ("on", 0)}, prompt="a cup on the table"
    )
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}


def test_both_paths_bind_text_in_any_language() -> None:
    for text, target in (("thêm 3 cái cốc", "cốc"), ("桌上要有三个杯子", "杯子")):
        for limits in (HUMAN_F4, READING):
            _, _, plan = plan_for([("entity", text)], target, limits=limits)
            assert len(plan.groups) == 1


@cache
def _property_case() -> tuple[str, RequirementLedger, Any]:
    prompt, ledger, plan = plan_for([("entity", "more mugs please")], "mugs")
    (group,) = plan.groups
    return prompt, ledger, group


# Property: a reading group adds exactly ``objects_to_add`` and nothing else.
@settings(max_examples=80, deadline=None)
@given(
    form=st.sampled_from(list(CountForm)),
    value=st.integers(1, 6),
    visible=st.integers(0, 6),
    new=st.integers(0, 8),
)
def test_a_reading_group_adds_exactly_the_derived_count_property(
    form: CountForm, value: int, visible: int, new: int
) -> None:
    prompt, ledger, group = _property_case()
    reply = parse_placement_reply(
        ledger,
        group,
        READING,
        reading_reply(form.value, value, "mugs please", target="mugs", visible=visible, new=new),
    )
    code = validate_placement(ledger, group, reply, READING, original_prompt=prompt).code
    reading = CountReading(form, value, "mugs please")
    expected = objects_to_add(reading, visible)
    # ``cbebd5be`` / decision 630: the structural check accepts any form whose quote is an exact
    # NFC substring of the prompt; the count comes from the model reading, the box count decides.
    assert reading_supported(reading, prompt)
    if expected.outcome == "add" and expected.count == new:
        assert code is None
    elif expected.outcome == "nothing":
        assert code is PlacementCode.NOTHING_TO_ADD
    else:
        assert code is PlacementCode.COUNT_INCONSISTENT


def _derive(fx: PlacementFixture, reply: dict[str, Any], automatic: AutomaticAddSettings) -> Any:
    ledger, evidence, stopped = planning_inputs(fx.stopped_evidence_bytes)
    return derive_selection(
        request=fx.proposal.parent_request,
        ledger=ledger,
        evidence=evidence.model_copy(update={"reply_payload": reply}),
        stopped_plan_sha256=stopped,
        planning=fx.proposal.placement_settings,
        guard=TEST_GUARD,
        limits=automatic,
    )


def stored_reading(
    fx: PlacementFixture, form: str, value: int, span: str, *, visible: int | None = None
) -> dict[str, Any]:
    """The fixture's stored reply, boxes unchanged, re-stated as a reading reply."""

    _, evidence, _ = planning_inputs(fx.stopped_evidence_bytes)
    reply = {key: item for key, item in evidence.reply_payload.items() if key != "required_total"}
    reply |= {"count_form": form, "count_value": value, "count_span": span}
    if visible is not None:
        reply["visible_count"] = visible
        reply["existing_boxes"] = [[i * 80, 0, i * 80 + 70, 70] for i in range(visible)]
    return reply


def _derive_reason(fx: PlacementFixture, reply: dict[str, Any]) -> str:
    with pytest.raises(AutomaticPlacementError) as caught:
        _derive(fx, reply, AUTOMATIC)
    assert caught.value.reason_code in AUTOMATIC_ADD_REASONS
    return caught.value.reason_code


def test_automatic_selection_takes_the_count_from_the_reading() -> None:
    fx = placement_fixture("A3")
    derived = _derive(fx, stored_reading(fx, "unquantified", 1, "a hat"), AUTOMATIC)
    assert derived.expected_count == 1 and len(derived.boxes) == 1
    # The same stored reply without a reading is refused in reading mode.
    _, evidence, _ = planning_inputs(fx.stopped_evidence_bytes)
    unread = {key: value for key, value in evidence.reply_payload.items() if key != "count_span"}
    assert _derive_reason(fx, unread) == REASON_PROPOSAL_INVALID
    # A digit-free span cannot refute a word count; the box count still has to agree.
    assert _derive_reason(fx, stored_reading(fx, "unquantified", 2, "a hat")) == (
        REASON_COUNT_MISMATCH
    )
    # ``cbebd5be`` / decision 630: the quote "a hat" is an exact substring, so a total or a
    # delta of 1 is taken from the model reading; the stored box count still has to agree
    # (the mismatch row above), and a quote the prompt does not hold is still refused (below).
    for form in ("total", "delta"):
        derived = _derive(fx, stored_reading(fx, form, 1, "a hat"), AUTOMATIC)
        assert derived.expected_count == 1 and len(derived.boxes) == 1
    assert _derive_reason(fx, stored_reading(fx, "delta", 1, "two hats")) == (
        REASON_COUNT_UNESTABLISHED
    )


def test_automatic_ordinal_reading_reasons() -> None:
    fx = placement_fixture("ORD", ordinal=2)
    span = "a second hat"
    assert _derive(fx, stored_reading(fx, "ordinal", 2, span), AUTOMATIC).expected_count == 1
    already = stored_reading(fx, "ordinal", 2, span, visible=2)
    assert _derive_reason(fx, already) == REASON_NOTHING_TO_ADD
    none_visible = stored_reading(fx, "ordinal", 2, span, visible=0)
    assert _derive_reason(fx, none_visible) == REASON_ORDINAL_COUNT_MISMATCH


def test_the_automatic_flag_reaches_only_the_enabled_automatic_planner_limits() -> None:
    def resolved(automatic: Any) -> Any:
        review = SimpleNamespace(automatic_add=automatic)
        return SimpleNamespace(settings=SimpleNamespace(correction=SimpleNamespace(review=review)))

    assert _automatic_add_on(resolved(AUTOMATIC)) is True
    disabled = AUTOMATIC.model_copy(update={"enabled": False})
    assert _automatic_add_on(resolved(disabled)) is False
    assert _automatic_add_on(resolved(None)) is False
    assert _automatic_add_on(SimpleNamespace(settings=SimpleNamespace(correction=None))) is False
    planning = placement_fixture("A3").proposal.placement_settings
    default = placement_limits_from_settings(planning)
    assert default is not None and default.automatic is False
    override = placement_limits_from_settings(
        planning.model_copy(update={"max_placement_context_bytes": 512}), automatic=True
    )
    assert override is not None and override.automatic is True
    assert override.max_placement_context_bytes == 512


@pytest.mark.parametrize("flag", [1, "true", None])
def test_placement_limits_reject_a_non_bool_automatic_flag(flag: object) -> None:
    with pytest.raises(ValueError, match="automatic flag"):
        replace(READING, automatic=flag)  # type: ignore[arg-type]


@pytest.mark.parametrize("bytes_limit", [0, True, "4096", None])
def test_placement_limits_reject_an_invalid_context_bound(bytes_limit: object) -> None:
    with pytest.raises(ValueError, match="context byte bound"):
        replace(READING, max_placement_context_bytes=bytes_limit)  # type: ignore[arg-type]
