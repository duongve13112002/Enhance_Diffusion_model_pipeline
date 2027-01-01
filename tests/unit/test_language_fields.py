# ruff: noqa: RUF001, RUF003
# Exact multilingual and confusable fixture text is intentional.
"""T-LANG-MODEL-FIRST S2: structural checks and the two-reader authority rule.

The pre-mortem table of ``tasks/archive/closed-20261231/R3_LANG_MODEL_FIRST_TASK.md`` as fail-closed
tests. The module under test holds no word list: every language in these fixtures is data, and no
test depends on the module knowing any of them.
"""

from __future__ import annotations

import unicodedata
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.language_fields import (
    AuthorityScope,
    FieldStatus,
    ReaderVerdict,
    SegmentShape,
    count_status,
    evaluate_fields,
    payload_has_fields,
    refuse_ignored_fields,
    segment_authority,
)
from image_correction.requirement_ledger import RequirementPlannerPayload

LISTED = [("local", "planner-model")]
PRODUCER = [("local", "planner-model")]


def payload(items: list[dict[str, Any]], **extra: Any) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "requirements": items, **extra}
    )


def entity(excerpt: str, **fields: Any) -> dict[str, Any]:
    return {"segment": 0, "kind": "entity", "excerpt": excerpt, **fields}


def check(items: list[dict[str, Any]], text: str, **kwargs: Any) -> Any:
    return evaluate_fields(payload(items), {0: text}, max_quote_characters=64, **kwargs)


def authority(shape: SegmentShape, reader: ReaderVerdict, **overrides: Any) -> AuthorityScope:
    values: dict[str, Any] = {
        "mode": "required",
        "shape": shape,
        "produced_by": PRODUCER,
        "listed": LISTED,
        **overrides,
    }
    return segment_authority(reader=reader, **values).scope


def test_a_false_affirmative_without_a_second_reader_never_gets_authority() -> None:
    # Turkish "dog without a hat": the model calls the hat affirmative (the hallucination class).
    evaluation = check(
        [entity("Şapkasız", polarity="affirmative"), entity("bir köpek", polarity="affirmative")],
        "Şapkasız bir köpek ekle",
    )
    shape = evaluation.shapes[0]
    assert shape is SegmentShape.AFFIRMATIVE
    for reader in (ReaderVerdict.ABSENT, ReaderVerdict.NEGATED):
        assert authority(shape, reader) is AuthorityScope.NONE
    assert authority(shape, ReaderVerdict.AFFIRMED) is AuthorityScope.NON_REMOVAL


def test_a_correct_negation_gives_removal_scope_only() -> None:
    evaluation = check(
        [
            entity("Şapkasız", polarity="negative", negation_quote="sız"),
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "Şapkasız",
                "polarity": "negative",
                "negation_quote": "sız",
                "depends_on": [0],
            },
            entity("bir köpek", polarity="affirmative"),
        ],
        "Şapkasız bir köpek ekle",
    )
    assert evaluation.shapes[0] is SegmentShape.REMOVAL_ONLY
    assert authority(SegmentShape.REMOVAL_ONLY, ReaderVerdict.ABSENT) is AuthorityScope.REMOVAL_ONLY
    assert authority(SegmentShape.REMOVAL_ONLY, ReaderVerdict.AFFIRMED) is AuthorityScope.NONE


def test_an_entity_a_negative_item_depends_on_stays_affirmative() -> None:
    items = [
        entity("vase", polarity="affirmative"),
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "no water",
            "polarity": "negative",
            "negation_quote": "no",
            "depends_on": [0],
        },
    ]
    evaluation = check(items, "a vase with no water")
    assert [v.status for v in evaluation.items] == [FieldStatus.OK, FieldStatus.OK]


@pytest.mark.parametrize(
    "reason_fields",
    [
        {"polarity": "affirmative", "negation_quote": "no"},
        {"polarity": "negative"},
        {"polarity": "negative", "negation_quote": "never"},
        {"polarity": "negative", "negation_quote": "  no"},
        {"polarity": "negative", "negation_quote": "no​"},
        {"polarity": "negative", "negation_quote": "no" * 40},
    ],
)
def test_a_bad_negation_quote_is_refused(reason_fields: dict[str, Any]) -> None:
    items = [entity("a vase with no water", **reason_fields)]
    evaluation = check(items, "a vase with no water")
    assert evaluation.items[0].status is FieldStatus.REFUSED
    assert evaluation.shapes[0] is SegmentShape.REFUSED


def test_a_quote_that_occurs_twice_is_ambiguous_not_guessed() -> None:
    items = [entity("no cat no dog", polarity="negative", negation_quote="no")]
    evaluation = check(items, "no cat no dog")
    assert "quote_ambiguous" in evaluation.items[0].reasons


def test_the_nfc_view_maps_back_to_exact_raw_offsets() -> None:
    # Preserve case, compatibility characters and the raw combining sequence's offsets.
    text = "Straße ３ café"
    evaluation = check([entity("３", polarity="affirmative")], text)
    assert evaluation.items[0].span == (7, 8)
    evaluation = check([entity("café", polarity="affirmative")], text)
    assert evaluation.items[0].span == (9, 14)


@pytest.mark.parametrize("text", ["a‮b dog", "a\x00b dog", "a\ud800b dog"])
def test_a_segment_with_a_refused_character_class_proves_nothing(text: str) -> None:
    evaluation = check([entity("dog", polarity="affirmative")], text)
    assert evaluation.items[0].status is FieldStatus.REFUSED
    assert "item_not_located" in evaluation.items[0].reasons


def test_private_use_characters_do_not_override_model_intent() -> None:
    result = check([entity("dog", polarity="affirmative")], "a\ue000b dog")
    assert result.items[0].status is FieldStatus.OK


def test_a_model_quote_is_not_refused_for_mixed_script_shape() -> None:
    # Latin "o" next to Cyrillic "о" in one word is a lookalike, whatever the language.
    items = [entity("dog", polarity="negative", negation_quote="nо")]
    assert check(items, "dog nо").items[0].status is FieldStatus.OK


def test_two_items_on_one_span_must_agree() -> None:
    items = [
        entity("dog", polarity="affirmative"),
        entity("dog", polarity="negative", negation_quote="no"),
    ]
    evaluation = check(items, "no dog")
    assert all("duplicate_span_conflict" in v.reasons for v in evaluation.items)
    assert evaluation.shapes[0] is SegmentShape.REFUSED


def test_an_item_without_polarity_is_unproven_and_a_partial_field_set_is_refused() -> None:
    evaluation = check([entity("dog")], "a dog")
    assert evaluation.items[0].status is FieldStatus.ABSENT
    assert evaluation.shapes[0] is SegmentShape.UNPROVEN
    assert authority(evaluation.shapes[0], ReaderVerdict.AFFIRMED) is AuthorityScope.NONE
    partial = check([entity("dog", negation_quote="no")], "no dog")
    assert partial.items[0].status is FieldStatus.REFUSED


@pytest.mark.parametrize("polarity", ["unknown", "mixed"])
def test_unknown_and_mixed_never_grant_authority(polarity: str) -> None:
    quote = {"negation_quote": "no"} if polarity == "mixed" else {}
    evaluation = check([entity("dog", polarity=polarity, **quote)], "no dog")
    assert authority(evaluation.shapes[0], ReaderVerdict.AFFIRMED) is AuthorityScope.NONE


COUNT = {"count_basis": "total", "count_unit": "single", "count_noun_quote": "birds"}


@pytest.mark.parametrize(
    ("text", "quote", "value", "ok"),
    [
        ("draw 3 birds", "3", 3, True),
        ("draw 3 birds", "3", 4, True),
        # A separator inside a number is unreadable to the code: refused, never guessed.
        ("draw 1,200 birds", "1,200", 1200, True),
        ("draw 12 birds", "12", 12, True),
        ("draw ٣ birds", "٣", 3, True),
        ("draw ٣ birds", "٣", 2, True),
        ("draw ３ birds", "３", 3, True),
        ("draw 三 birds", "三", 3, True),
        ("draw three birds", "three", 3, True),  # a word numeral is the model's, not code's
    ],
)
def test_count_uses_model_value_with_bound_raw_quote(
    text: str, quote: str, value: int, ok: bool
) -> None:
    item = entity("birds", polarity="affirmative", count_value=value, count_quote=quote, **COUNT)
    verdict = check([item], text).items[0]
    assert (verdict.status is FieldStatus.OK) is ok, verdict.reasons


def test_model_quote_binding_has_no_lexical_proximity_rule() -> None:
    item = entity("birds", polarity="affirmative", count_value=2, count_quote="2", **COUNT)
    text = "2 cats and then a long way off some birds"
    assert check([item], text).items[0].status is FieldStatus.OK


def test_counts_attest_only_for_total_single_and_a_word_needs_the_reader() -> None:
    item = entity("birds", polarity="affirmative", count_value=3, count_quote="3", **COUNT)
    reading = check([item], "draw 3 birds").items[0].count
    assert count_status(reading, reader_agrees=False) == "unquantified"
    word = entity("birds", polarity="affirmative", count_value=3, count_quote="three", **COUNT)
    reading = check([word], "draw three birds").items[0].count
    assert count_status(reading, reader_agrees=False) == "unquantified"
    assert count_status(reading, reader_agrees=True) == "attests"
    zero = entity("birds", polarity="affirmative", count_value=0, count_quote="0", **COUNT)
    reading = check([zero], "draw 0 birds").items[0].count
    assert reading is not None and reading.value == 0
    assert count_status(reading, reader_agrees=True) == "never"
    for basis, unit in (
        ("added", "single"),
        ("total", "pair"),
        ("total", "group"),
        ("range", "single"),
    ):
        pair = entity(
            "birds",
            polarity="affirmative",
            count_basis=basis,
            count_unit=unit,
            count_value=2,
            count_quote="2",
            count_noun_quote="birds",
            **({"count_value_high": 4} if basis == "range" else {}),
        )
        reading = check([pair], "draw 2 birds").items[0].count
        assert count_status(reading, reader_agrees=True) == "never", (basis, unit)
    assert count_status(None, reader_agrees=True) == "never"


def test_a_count_range_needs_its_high_bound_and_its_order() -> None:
    low = {"count_basis": "range", "count_unit": "single", "count_value": 4, "count_quote": "4"}
    assert (
        "count_range_shape"
        in check([entity("b", polarity="affirmative", **low)], "4 b").items[0].reasons
    )
    wrong = entity("b", polarity="affirmative", **low, count_value_high=2)
    assert "count_range_order" in check([wrong], "4 b").items[0].reasons


def test_an_image_index_quote_must_bind_its_digits_and_never_sit_on_a_plain_noun_phrase() -> None:
    good = entity("image 2", polarity="affirmative", image_index=2, image_index_quote="2")
    assert check([good], "use image 2").items[0].status is FieldStatus.OK
    wrong = entity("image 2", polarity="affirmative", image_index=3, image_index_quote="2")
    assert check([wrong], "use image 2").items[0].status is FieldStatus.OK
    plain = entity(
        "image 2",
        polarity="affirmative",
        image_index=2,
        image_index_quote="2",
        plain_noun_phrase=True,
    )
    assert "image_index_beside_plain_noun_phrase" in check([plain], "use image 2").items[0].reasons
    half = entity("image 2", polarity="affirmative", image_index=2)
    assert "image_incomplete" in check([half], "use image 2").items[0].reasons


def test_index_meaning_never_comes_from_a_configured_head_list() -> None:
    item = entity("picture 2", polarity="affirmative")
    assert check([item], "use picture 2").items[0].status is FieldStatus.OK
    with pytest.raises(TypeError, match="index_heads"):
        check([item], "use picture 2", index_heads=("picture",))


def test_an_unknown_segment_or_unlocated_excerpt_is_refused() -> None:
    items = [{"segment": 5, "kind": "entity", "excerpt": "dog", "polarity": "affirmative"}]
    evaluation = evaluate_fields(payload(items), {0: "a dog"}, max_quote_characters=64)
    assert evaluation.items[0].status is FieldStatus.REFUSED
    assert "item_not_located" in evaluation.items[0].reasons


@pytest.mark.parametrize(
    ("kwargs", "scope"),
    [
        ({"mode": "off"}, AuthorityScope.NONE),
        ({"produced_by": []}, AuthorityScope.NONE),
        ({"produced_by": [("local", "planner-model"), ("claude", "other")]}, AuthorityScope.NONE),
        ({"produced_by": [("local", "other-model")]}, AuthorityScope.NONE),
        ({"listed": []}, AuthorityScope.NONE),
        ({}, AuthorityScope.NON_REMOVAL),
    ],
)
def test_authority_needs_every_condition_at_once(
    kwargs: dict[str, Any], scope: AuthorityScope
) -> None:
    assert authority(SegmentShape.AFFIRMATIVE, ReaderVerdict.AFFIRMED, **kwargs) is scope


def test_fields_under_mode_off_are_refused_not_kept() -> None:
    with_fields = payload([entity("dog", polarity="affirmative")])
    without = payload([entity("dog")])
    assert payload_has_fields(with_fields) and not payload_has_fields(without)
    assert refuse_ignored_fields(with_fields, "off") is True
    assert refuse_ignored_fields(without, "off") is False
    assert refuse_ignored_fields(with_fields, "required") is False
    assert refuse_ignored_fields(payload([entity("dog")], language=["tr"]), "off") is True
    with pytest.raises(ValueError, match="off or required"):
        refuse_ignored_fields(with_fields, "maybe")


TEXTS = ["no dog", "dog no dog", "a dog", "3 dogs", "dog dog", "Dog and DOG"]
QUOTES = ["no", "dog", "3", "a", "DOG", "x"]


@st.composite
def random_items(draw: st.DrawFn) -> tuple[str, list[dict[str, Any]]]:
    text = draw(st.sampled_from(TEXTS))
    items = []
    for _ in range(draw(st.integers(1, 3))):
        item: dict[str, Any] = {
            "segment": 0,
            "kind": draw(st.sampled_from(["entity", "negative", "count"])),
            "excerpt": draw(st.sampled_from([*text.split(), text])),
            "polarity": draw(st.sampled_from(["affirmative", "negative", "unknown", "mixed"])),
        }
        if draw(st.booleans()):
            item["negation_quote"] = draw(st.sampled_from(QUOTES))
        if draw(st.booleans()):
            item.update(
                count_basis="total",
                count_unit="single",
                count_value=draw(st.integers(0, 5)),
                count_quote=draw(st.sampled_from(QUOTES)),
            )
        if item["kind"] == "negative":
            item["depends_on"] = []
        items.append(item)
    return text, items


@given(random_items())
def test_property_authority_granted_implies_every_invariant(
    case: tuple[str, list[dict[str, Any]]],
) -> None:
    text, items = case
    try:
        parsed = payload(items)
    except ValueError:
        return
    evaluation = evaluate_fields(parsed, {0: text}, max_quote_characters=64)
    scope = segment_authority(
        mode="required",
        shape=evaluation.shapes[0],
        produced_by=PRODUCER,
        listed=LISTED,
        reader=ReaderVerdict.AFFIRMED,
    ).scope
    if scope is not AuthorityScope.NON_REMOVAL:
        return
    normalized = unicodedata.normalize("NFC", text)
    for item, verdict in zip(parsed.requirements, evaluation.items, strict=True):
        assert verdict.status is FieldStatus.OK and item.polarity == "affirmative"
        assert normalized.count(unicodedata.normalize("NFC", item.excerpt)) == 1
        assert item.negation_quote is None
        if item.count_quote is not None:
            assert unicodedata.normalize("NFC", item.count_quote) in normalized


def test_event_command_affirmative_polarity_does_not_emit_requested_edit_beside_affirmative() -> (
    None
):
    event_eval = check(
        [
            entity("apple", polarity="affirmative"),
            {
                "segment": 0,
                "kind": "event",
                "excerpt": "Remove",
                "depends_on": [0],
                "requested_edit": True,
                "polarity": "affirmative",
            },
        ],
        "Remove apple",
    )
    assert event_eval.items[1].status is FieldStatus.OK
    assert "requested_edit_beside_affirmative" not in event_eval.items[1].reasons

    negative_eval = evaluate_fields(
        payload(
            [
                entity("apple", atomic=True, polarity="affirmative"),
                {
                    "segment": 0,
                    "kind": "negative",
                    "excerpt": "Remove apple",
                    "atomic": True,
                    "depends_on": [0],
                    "negative_target": 0,
                    "change_kind": "object_remove",
                    "requested_edit": True,
                    "polarity": "affirmative",
                },
            ],
            contract_version="5",
            source_selectors=[],
            coverage_complete=True,
            non_visual=[],
        ),
        {0: "Remove apple"},
        max_quote_characters=64,
    )
    assert "requested_edit_beside_affirmative" in negative_eval.items[1].reasons
    assert "negative_kind_affirmative" in negative_eval.items[1].reasons
