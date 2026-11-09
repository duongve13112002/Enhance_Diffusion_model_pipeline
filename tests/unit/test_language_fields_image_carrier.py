"""T-LANG-MODEL-FIRST B1/G3: the image number as a checked ledger field, and quotes across a split.

The prompts below are data in several languages; the code under test reads none of their words
(only exact NFC quotations and offsets). Labelled doubles: each planner payload is a
hand-written reply standing for what a model stated; no model is called.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.language_fields import (
    FieldStatus,
    SegmentShape,
    attach_language_record,
    evaluate_fields,
    ledger_image_indexes,
    ledger_record,
    segment_windows,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    LanguageImageRecord,
    LanguageItemRecord,
    RequirementPlannerPayload,
)
from tests.unit.test_language_fields_runtime import BASE_LEDGER


def envelope(text: str) -> Any:
    return build_prompt_envelope(
        prompt_id="prompt-1",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def payload(items: list[dict[str, Any]]) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "requirements": items}
    )


def evaluate(text: str, items: list[dict[str, Any]], *, windows: bool = True) -> Any:
    parts = segment_prompt(envelope(text))
    return evaluate_fields(
        payload(items),
        {part.index: part.text for part in parts},
        max_quote_characters=64,
        windows=segment_windows(text, parts) if windows else None,
    )


def item(segment: int, excerpt: str, **fields: Any) -> dict[str, Any]:
    return {
        "segment": segment,
        "kind": "entity",
        "excerpt": excerpt,
        "polarity": "affirmative",
        **fields,
    }


# prompt, the segment the item sits in, its excerpt, the number and the quote that states it.
SPLIT_CASES = [
    ("Bir kedi çiz. 2. resimdeki gibi", 2, "resimdeki gibi", 2, "2."),
    ("Draw a cat. 1. like the first picture", 2, "like the first picture", 1, "1."),
    ("Zeichne eine Katze. 3. Bild wie oben", 2, "Bild wie oben", 3, "3."),
    ("猫を描く。 2。 の画像と同じ", 2, "の画像と同じ", 2, "2。"),
]


@pytest.mark.parametrize(("text", "segment", "excerpt", "number", "quote"), SPLIT_CASES)
def test_an_image_quote_may_cross_the_split_the_punctuation_made(
    text: str, segment: int, excerpt: str, number: int, quote: str
) -> None:
    parts = segment_prompt(envelope(text))
    if not any(part.text == excerpt for part in parts):
        pytest.skip("the splitter did not cut this prompt before the excerpt")
    fields = {"image_index": number, "image_index_quote": quote.rstrip(".。")}
    items = [item(next(p.index for p in parts if p.text == excerpt), excerpt, **fields)]
    inside = evaluate(text, items, windows=False)
    across = evaluate(text, items)
    assert across.items[0].status is FieldStatus.OK, across.items[0].reasons
    assert across.items[0].image_index == number
    # Without the window the quote lies in another segment, so the old rule refuses it.
    assert "image_quote_not_in_segment" in inside.items[0].reasons


def test_the_turkish_ordinal_prompt_keeps_its_split_and_still_reads_the_number() -> None:
    text = "2. resimdeki gibi"
    parts = segment_prompt(envelope(text))
    assert [part.text for part in parts] == ["2.", "resimdeki gibi"]
    evaluation = evaluate(text, [item(1, "resimdeki gibi", image_index=2, image_index_quote="2")])
    assert evaluation.items[0].status is FieldStatus.OK
    assert evaluation.items[0].image_index == 2


def test_buy_two_do_not_buy_three_is_split_into_two_segments_with_their_own_meaning() -> None:
    text = "Buy 2 apples. Do not buy 3."
    count = {"count_basis": "total", "count_unit": "single", "count_noun_quote": "apples"}
    evaluation = evaluate(
        text,
        [
            item(0, "Buy 2 apples", count_value=2, count_quote="2", **count),
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": "Do not buy 3",
                "polarity": "negative",
                "negation_quote": "Do not",
            },
        ],
    )
    assert [v.status for v in evaluation.items] == [FieldStatus.OK, FieldStatus.OK]
    assert evaluation.items[0].count is not None and evaluation.items[0].count.value == 2
    assert evaluation.shapes[0] is SegmentShape.AFFIRMATIVE
    assert evaluation.shapes[1] is SegmentShape.REMOVAL_ONLY


def test_a_repeated_quote_is_ambiguous_without_a_proximity_rule() -> None:
    text = "Buy 2 cats. Buy 2 dogs."
    count = {"count_basis": "total", "count_unit": "single", "count_value": 2, "count_quote": "2"}
    evaluation = evaluate(
        text,
        [
            item(0, "Buy 2 cats", count_noun_quote="cats", **count),
            item(1, "Buy 2 dogs", count_noun_quote="dogs", **count),
        ],
    )
    assert [v.status for v in evaluation.items] == [FieldStatus.REFUSED, FieldStatus.REFUSED]
    assert all(v.reasons == ("count_quote_ambiguous",) for v in evaluation.items)


def test_unique_quotes_bind_without_distance_or_numeral_interpretation() -> None:
    text = "Draw 7 cats. A fox. A dog sits"
    far = evaluate(text, [item(2, "A dog sits", image_index=7, image_index_quote="7")])
    assert far.items[0].status is FieldStatus.OK
    assert far.items[0].image_index == 7
    near = evaluate(
        "Bir kedi. 2. resimdeki gibi",
        [item(2, "resimdeki gibi", image_index=3, image_index_quote="2")],
    )
    assert near.items[0].status is FieldStatus.OK
    assert near.items[0].image_index == 3  # The model value, not an integer parsed from the quote.
    absent = evaluate(text, [item(2, "A dog sits", image_index=7, image_index_quote="missing")])
    assert absent.items[0].reasons == ("image_quote_not_in_segment",)


def test_a_unique_quote_does_not_depend_on_intervening_words() -> None:
    result = evaluate(
        "Zeichne 5 Füchse. Ein Hund sitzt",
        [item(1, "Ein Hund sitzt", image_index=5, image_index_quote="5")],
    )
    assert result.items[0].status is FieldStatus.OK
    assert result.items[0].image_index == 5


def test_repeated_quotes_stay_ambiguous_for_every_item_position() -> None:
    text = "1. Foto. 1. Foto"
    parts = segment_prompt(envelope(text))
    assert len(parts) == 4
    both = evaluate(text, [item(1, "Foto", image_index=1, image_index_quote="1")])
    assert both.items[0].reasons == ("image_quote_ambiguous",)
    last = evaluate(text, [item(3, "Foto", image_index=1, image_index_quote="1")])
    assert last.items[0].status is FieldStatus.REFUSED
    assert last.items[0].reasons == ("image_quote_ambiguous",)


def test_the_record_carries_a_checked_image_number_and_omits_it_otherwise() -> None:
    text = "Bir kedi çiz. 2. resimdeki gibi"
    parts = segment_prompt(envelope(text))
    starts = {part.index: part.start for part in parts}
    evaluation = evaluate(
        text,
        [
            item(0, "Bir kedi çiz"),
            item(2, "resimdeki gibi", image_index=2, image_index_quote="2"),
        ],
    )
    record = ledger_record(evaluation, max_quote_characters=64, segment_starts=starts)
    assert record.items[0].image_index is None
    stated = record.items[1].image_index
    assert stated is not None and stated.index == 2
    assert text[stated.start : stated.end] == "resimdeki gibi"
    assert "image_index" not in record.items[0].model_dump_json()
    assert '"image_index"' in record.items[1].model_dump_json()
    # A record minted before the carrier reads back unchanged.
    bare = LanguageItemRecord(item=0, segment=0, status="ok")
    assert LanguageItemRecord.model_validate_json(bare.model_dump_json()) == bare


def test_a_refused_item_carries_no_image_number() -> None:
    text = "Bir kedi çiz. 2. resimdeki gibi"
    parts = segment_prompt(envelope(text))
    evaluation = evaluate(text, [item(2, "resimdeki gibi", image_index=2, image_index_quote="9")])
    record = ledger_record(
        evaluation, max_quote_characters=64, segment_starts={p.index: p.start for p in parts}
    )
    assert record.items[0].image_index is None


def _ledger_with(spans: list[tuple[int, int]], stated: list[tuple[int, int, int]]) -> Any:
    template = BASE_LEDGER.requirements[0]
    requirements = tuple(
        template.model_copy(
            update={
                "id": f"item-{index}",
                "kind": RequirementKind.ENTITY,
                "source": template.source.model_copy(update={"start": start, "end": end}),
            }
        )
        for index, (start, end) in enumerate(spans)
    )
    record = BASE_LEDGER.language_fields
    assert record is not None
    items = tuple(
        LanguageItemRecord(
            item=index,
            segment=0,
            status="ok",
            image_index=LanguageImageRecord(index=number, start=start, end=end),
        )
        for index, (start, end, number) in enumerate(stated)
    )
    return BASE_LEDGER.model_copy(
        update={
            "requirements": requirements,
            "language_fields": record.model_copy(update={"items": items, "shapes": ()}),
        }
    )


def test_the_reader_requires_one_exact_requirement_span_and_refuses_overlap() -> None:
    assert ledger_image_indexes(_ledger_with([(10, 20)], [(10, 20, 2), (30, 40, 5)])) == {
        "item-0": 2
    }
    assert ledger_image_indexes(_ledger_with([(10, 20)], [(12, 18, 2)])) == {}
    assert ledger_image_indexes(_ledger_with([(10, 20)], [(10, 20, 2), (10, 20, 3)])) == {}
    assert ledger_image_indexes(_ledger_with([(10, 20)], [(12, 18, 2), (15, 25, 3)])) == {}
    assert ledger_image_indexes(_ledger_with([(10, 20)], [(20, 25, 2)])) == {}
    placed = _ledger_with([(10, 20)], [(12, 18, 2)])
    assert ledger_image_indexes(placed.model_copy(update={"language_fields": None})) == {}


def test_attach_language_record_reads_the_number_across_a_split_end_to_end() -> None:
    text = "Bir kedi çiz. 2. resimdeki gibi"
    env = envelope(text)
    reply = payload(
        [item(0, "Bir kedi çiz"), item(2, "resimdeki gibi", image_index=2, image_index_quote="2")]
    )
    ledger = attach_language_record(BASE_LEDGER, reply, env, max_quote_characters=64)
    assert ledger.language_fields is not None
    assert ledger.language_fields.items[1].image_index is not None


@given(
    number=st.integers(min_value=1, max_value=64),
    other=st.integers(min_value=1, max_value=64),
    word=st.sampled_from(["foto", "resim", "图片", "ảnh", "bild", "изображение"]),
)
def test_property_a_carried_number_is_the_explicit_model_value(
    number: int, other: int, word: str
) -> None:
    text = f"{word} {number}. {word} x"
    parts = segment_prompt(envelope(text))
    index = parts[-1].index
    result = evaluate(
        text, [item(index, f"{word} x", image_index=other, image_index_quote=str(number))]
    )
    verdict = result.items[0]
    assert verdict.status is FieldStatus.OK
    assert verdict.image_index == other
