"""The enhancer states its image references (T-LANG-MODEL-FIRST batch 6, decision 589).

The code reads no number word: a reply's ``image_references`` is the model's own statement of the
image numbers its rewrite names, and the code only checks structure (the quote occurs once in the
rewrite, its digits read as the stated number, the number names an attached image). Every reply in
this file is a labelled hand-written double, never live model evidence.
"""

from __future__ import annotations

import json
import string
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.prompt_enhancement as enhancement
from image_correction.image_references import EnhancerImageReference
from image_correction.json_depth import validate_json_bounded
from image_correction.prompt_enhancement import (
    REWRITE_STAGE,
    EnhancementOutput,
    image_index_refusal,
    stated_image_indexes,
)
from tests.support.model_text import clear_reader
from tests.unit.test_generation_enhancement import GenHarness, attachment
from tests.unit.test_prompt_enhancement_modes import rewrite

QUOTE_BOUND = 64
ARABIC_INDIC_TWO = chr(0x0662)
FULLWIDTH_TWO_DIGIT = chr(0xFF12)

# (rewrite text, stated index, the quote the model read it from): several languages and mixed
# sentences. Word numerals carry no digits, so only their position and attachment are checked.
STATED = [
    ("a red fox, a collar as in the second picture", 2, "the second picture"),
    ("ein Fuchs wie auf Bild zwei", 2, "Bild zwei"),
    ("2. resimdeki tilki gibi", 2, "2. resimdeki"),
    ("con cáo như trong ảnh thứ ba", 3, "ảnh thứ ba"),
    ("背景像第三张图", 3, "第三张图"),
    ("1枚目の画像のように", 1, "1枚目の画像"),
    ("fox, 사진 2 처럼", 2, "사진 2"),
    ("a fox like the 画像2 one in the snow", 2, "画像2"),
    (f"un zorro como en la imagen {ARABIC_INDIC_TWO}", 2, f"imagen {ARABIC_INDIC_TWO}"),
    (f"a fox, photo {FULLWIDTH_TWO_DIGIT}", 2, f"photo {FULLWIDTH_TWO_DIGIT}"),
]


@pytest.mark.parametrize(("text", "index", "quote"), STATED)
def test_a_stated_reference_refuses_the_rewrite_in_any_language(
    text: str, index: int, quote: str
) -> None:
    reference = EnhancerImageReference(index=index, quote=quote)
    attached = max(index, 3)
    assert image_index_refusal(
        text,
        attached,
        subject="candidate",
        references=(reference,),
        max_quote_characters=QUOTE_BOUND,
    ) == ("candidate_contains_image_index")
    # The same statement with fewer attached images names no attached image at all.
    assert image_index_refusal(
        text,
        index - 1,
        subject="candidate",
        references=(reference,),
        max_quote_characters=QUOTE_BOUND,
    ) == ("candidate_image_index_unbound")
    assert stated_image_indexes(text, (reference,)) == (index,)


@pytest.mark.parametrize(("text", "index", "quote"), STATED)
def test_empty_statement_has_no_structural_claim_and_needs_reader_two(
    text: str, index: int, quote: str
) -> None:
    # This structural helper grants no semantic authority; the full path requires Reader 2.
    del quote
    assert image_index_refusal(text, 3, subject="candidate") is None
    assert stated_image_indexes(text) == ()


@pytest.mark.parametrize(
    ("text", "index", "quote"),
    [
        ("a fox like the second picture", 2, "a third thing"),
        ("ein Fuchs wie Bild zwei und Bild zwei", 2, "Bild zwei"),
        ("a fox like the second picture", 2, "the second picture "),
        ("a fox like the second picture", 2, "x" * (QUOTE_BOUND + 1)),
        ("a fox like the second picture", 2, ""),
    ],
)
def test_a_statement_that_fails_the_machine_check_is_refused_as_invalid(
    text: str, index: int, quote: str
) -> None:
    reference = EnhancerImageReference(index=index, quote=quote)
    assert image_index_refusal(
        text,
        3,
        subject="candidate",
        references=(reference,),
        max_quote_characters=QUOTE_BOUND,
    ) == ("candidate_image_reference_invalid")


@pytest.mark.parametrize(
    ("text", "index", "quote"),
    [
        ("a fox like image 3", 2, "image 3"),
        ("a fox like the second picture", 2, " the second picture"),
        ("第三张图 and 第二张图", 2, "第三张图"),
    ],
)
def test_a_statement_whose_digits_differ_is_no_longer_read_but_the_text_is_still_refused(
    text: str, index: int, quote: str
) -> None:
    # ``cbebd5be`` / decisions 630-631: ``_digits_problem`` no longer reads the numerals of a
    # quote, so the stated index is not compared with them and ``candidate_image_reference_invalid``
    # is gone for these shapes. The text itself still carries an image index (or a quote with
    # a stray edge space) and is refused as ``candidate_contains_image_index``; the job ends in
    # the plain prompt, never in an enhanced one.
    reference = EnhancerImageReference(index=index, quote=quote)
    assert image_index_refusal(
        text,
        3,
        subject="candidate",
        references=(reference,),
        max_quote_characters=QUOTE_BOUND,
    ) == ("candidate_contains_image_index")


def test_one_bad_entry_among_good_ones_refuses_the_list() -> None:
    text = "a fox like the second picture and the third one"
    good = EnhancerImageReference(index=2, quote="the second picture")
    bad = EnhancerImageReference(index=3, quote="the fourth one")
    assert image_index_refusal(
        text, 3, subject="candidate", references=(good, bad), max_quote_characters=QUOTE_BOUND
    ) == ("candidate_image_reference_invalid")


def test_stated_references_need_the_quote_bound() -> None:
    reference = EnhancerImageReference(index=1, quote="the first picture")
    with pytest.raises(ValueError, match="max_quote_characters"):
        image_index_refusal("the first picture", 1, subject="candidate", references=(reference,))


def test_the_code_tag_styles_still_refuse_without_any_statement() -> None:
    assert image_index_refusal("a fox <image2>", 3, subject="candidate") == (
        "candidate_contains_image_index"
    )
    assert image_index_refusal("a fox image 9", 3, subject="candidate") == (
        "candidate_image_index_unbound"
    )


def test_no_number_word_table_is_left_in_the_enhancer() -> None:
    for name in (
        "_EN_CARDINALS",
        "_EN_ORDINALS",
        "_VI_CARDINALS",
        "_INDEX_PHRASES",
        "_CJK_NUMERALS",
        "_NUMBER_VALUES",
        "enhancer_image_indexes",
    ):
        assert not hasattr(enhancement, name), name


# The wire: required in every mode, exact entries, local validation even if a server ignores it.


def test_the_reply_schema_requires_both_fields_and_exact_entries() -> None:
    schema = EnhancementOutput.model_json_schema()
    assert set(schema["required"]) == {"prompt", "image_references"}
    entry = next(iter(schema["$defs"].values()))
    assert set(entry["required"]) == {"index", "quote"} and entry["additionalProperties"] is False


@pytest.mark.parametrize(
    "content",
    [
        '{"prompt": "a fox"}',
        '{"prompt": "a fox", "image_references": null}',
        '{"prompt": "a fox", "image_references": [{"index": 0, "quote": "x"}]}',
        '{"prompt": "a fox", "image_references": [{"index": true, "quote": "x"}]}',
        '{"prompt": "a fox", "image_references": [{"index": "2", "quote": "x"}]}',
        '{"prompt": "a fox", "image_references": [{"index": 2}]}',
        '{"prompt": "a fox", "image_references": [{"index": 2, "quote": "x", "extra": 1}]}',
        '{"prompt": "a fox", "image_references": [], "extra": 1}',
    ],
)
def test_a_reply_without_an_exact_statement_is_refused(content: str) -> None:
    with pytest.raises(ValidationError):
        validate_json_bounded(EnhancementOutput, content, max_depth=8)


def test_a_reply_with_statements_parses_to_checked_entries() -> None:
    content = json.dumps(
        {"prompt": "fox", "image_references": [{"index": 2, "quote": "ảnh thứ hai"}]},
        ensure_ascii=False,
    )
    output = validate_json_bounded(EnhancementOutput, content, max_depth=8)
    assert output.image_references == (EnhancerImageReference(index=2, quote="ảnh thứ hai"),)


# End-to-end structural refusals, after a separately labelled Reader-2 response.


def _reader_with_unsafe_candidate() -> Any:
    """A reader that declares the candidate field unsafe by its structured path, never by text.

    ``737670bd`` moved ``clear_reader`` from ``unsafe_texts`` to ``unsafe_field_ids``; the field
    id is read from the request by its path, as ``test_auto_reference_synthesis`` does.
    """

    reader = clear_reader()

    def judge(**kwargs: Any) -> Any:
        fields = json.loads(kwargs["user_text"])["fields"]
        by_path = {item["path"]: item["field_id"] for item in fields}
        unsafe = (by_path["enhancer.candidate"],)
        return clear_reader(unsafe_field_ids=unsafe).judge(**kwargs)

    return replace(reader, judge=judge)


@pytest.mark.asyncio
@pytest.mark.parametrize(("candidate", "index", "quote"), STATED)
async def test_reader_two_refuses_omitted_prose_references(candidate, index, quote):
    del index, quote
    harness = GenHarness({REWRITE_STAGE: [rewrite(candidate)]})
    harness.enhancer._model_text_reader = _reader_with_unsafe_candidate()
    result = await harness.run(references=(attachment(1), attachment(2)))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"].startswith("model_text_reader_")
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("candidate", "references", "count", "reason"),
    [
        (
            "a red fox, twilight, a collar as in the second picture",
            [(2, "the second picture")],
            2,
            "candidate_contains_image_index",
        ),
        (
            "a red fox, twilight, collar of ảnh thứ ba",
            [(3, "ảnh thứ ba")],
            2,
            "candidate_image_index_unbound",
        ),
        (
            "a red fox, twilight, 图1 collar",
            [(1, "no such quote")],
            2,
            "candidate_image_reference_invalid",
        ),
    ],
)
async def test_a_stated_reference_ends_the_attempt_before_any_ledger_call(
    candidate: str, references: list[tuple[int, str]], count: int, reason: str
) -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite(candidate, references)]})
    result = await harness.run(references=tuple(attachment(n) for n in range(1, count + 1)))
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert result.lineage["image_index_tokens"] == [index for index, _ in references]
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]


@pytest.mark.asyncio
async def test_a_reply_missing_the_list_is_an_invalid_output() -> None:
    harness = GenHarness({REWRITE_STAGE: ['{"prompt": "a red fox, twilight, a silver collar"}']})
    result = await harness.run(references=(attachment(1),))
    assert result.enhanced_prompt is None and result.lineage["reason"] == "invalid_output"


# Property: the checks read structure only, whatever the words and script are.

SCRIPTS = [
    string.ascii_lowercase,
    "абвгдежзиклмнопрстуф",
    "あいうえおかきくけこ",
    "가나다라마바사아자차",
    "अआइईउऊएऐओऔ",
]
WORD = st.sampled_from(SCRIPTS).flatmap(
    lambda alphabet: st.text(alphabet=alphabet, min_size=1, max_size=8)
)


@given(WORD, WORD, WORD, st.integers(1, 9), st.integers(0, 9))
def test_property_a_valid_statement_always_refuses_by_number_and_never_by_word(
    before: str, noun: str, after: str, number: int, count: int
) -> None:
    quote = f"{noun} {number}"
    text = f"{before} {quote} {after}"
    reference = EnhancerImageReference(index=number, quote=quote)
    unbound = number > count
    expected = "candidate_image_index_unbound" if unbound else "candidate_contains_image_index"
    # A quote that is also a substring of an earlier word makes it ambiguous: that is invalid.
    if text.count(quote) != 1:
        expected = "candidate_image_reference_invalid"
    assert (
        image_index_refusal(
            text,
            count,
            subject="candidate",
            references=(reference,),
            max_quote_characters=QUOTE_BOUND,
        )
        == expected
    )


@given(WORD, WORD, st.integers(0, 9))
def test_property_prose_without_digits_or_a_statement_is_never_refused(
    first: str, second: str, count: int
) -> None:
    assert image_index_refusal(f"{first} {second}", count, subject="candidate") is None


@given(WORD, st.integers(1, 9), st.integers(1, 9))
def test_property_digits_that_differ_from_the_stated_number_are_still_refused(
    noun: str, stated: int, written: int
) -> None:
    # ``cbebd5be`` / decisions 630-631: the digits are no longer compared with the stated index;
    # the text with an image number is refused by name, never admitted.
    if stated == written:
        return
    quote = f"{noun} {written}"
    reference = EnhancerImageReference(index=stated, quote=quote)
    assert image_index_refusal(
        f"x {quote} y",
        9,
        subject="candidate",
        references=(reference,),
        max_quote_characters=QUOTE_BOUND,
    ) in {"candidate_contains_image_index", "candidate_image_reference_invalid"}


def test_the_reply_double_helper_builds_the_documented_shape() -> None:
    document: Any = json.loads(rewrite("a fox", [(1, "x")]))
    assert document == {"prompt": "a fox", "image_references": [{"index": 1, "quote": "x"}]}
