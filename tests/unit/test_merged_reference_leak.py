"""The reference-text leak check is script-neutral and compares what the model was shown.

R-261 (zero reference text leaks; messy and multilingual input), R3-MERGED-VLM M3a fix round 1.
Pure functions of text: no model, no transport. The invariant: a prompt carries reference text
when it repeats a span of the shown description of at least ``min_span_bytes`` UTF-8 bytes in
either of the guard's folded comparison streams, with the corresponding exemptions applied, or
carries a non-alphabetic concept id as a token. No test depends on a word list or a language.
"""

# ruff: noqa: RUF001 (fullwidth, no-break and non-Latin characters are the fixtures under test)
from __future__ import annotations

import unicodedata
from typing import Literal

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import MergedVlmSettings
from image_correction.merged_reference_leak import (
    carries_reference_text,
    letters_only,
    minimal_spans,
    reference_match_lines,
)
from image_correction.merged_vlm_contract import RetrievedConcept
from tests.unit.merged_vlm_service_doubles import SETTINGS

K = 24


def test_occurrences_preserve_overlaps_and_empty_separators() -> None:
    assert reference_match_lines(
        ("a", "a", "", "a", "aa"),
        original="",
        shown=(),
        image_texts=("aa",),
        min_span_bytes=2,
    ) == frozenset({(0, 1), (1, 3), (3, 4), (4, 4)})


def test_occurrences_cover_both_folds_and_concept_tokens() -> None:
    concept = RetrievedConcept("gate_1", "Marina", "Marina")
    assert reference_match_lines(
        ("Café", "unrelated", "CA", "FE", "Gate_1", "xgate_1", "GATE_1", "Marina"),
        original="",
        shown=(concept,),
        image_texts=("café",),
        min_span_bytes=4,
    ) == frozenset({(0, 0), (2, 3), (4, 4), (6, 6)})


def test_occurrences_preserve_original_and_name_exemptions() -> None:
    concept = RetrievedConcept("gate_1", "Marina", "Marina")
    assert (
        reference_match_lines(
            ("Marina", "gate_1", "riverside"),
            original="gate_1 riverside",
            shown=(concept,),
            image_texts=("riverside",),
            min_span_bytes=4,
        )
        == frozenset()
    )


def test_occurrences_keep_byte_thresholds_for_concept_descriptions() -> None:
    concept = RetrievedConcept("city", "example", "東京")
    lines = ("東", "京", "東京")
    assert reference_match_lines(
        lines, original="", shown=(concept,), image_texts=(), min_span_bytes=6
    ) == frozenset({(0, 1), (2, 2)})
    with pytest.raises(ValueError, match="positive integer"):
        reference_match_lines(
            lines, original="", shown=(concept,), image_texts=(), min_span_bytes=0
        )


def test_occurrences_never_guess_ownership_when_a_mark_combines_across_lines() -> None:
    assert (
        reference_match_lines(
            ("e", "\u0301"), original="", shown=(), image_texts=("é",), min_span_bytes=2
        )
        is None
    )


@given(
    lines=st.lists(st.text("ab", min_size=0, max_size=5), min_size=1, max_size=6),
    needle=st.text("ab", min_size=1, max_size=6),
)
def test_occurrences_match_an_independent_exhaustive_locator(lines: list[str], needle: str) -> None:
    owners = [(i, char) for i, line in enumerate(lines) for char in line]
    expected = set()
    for start in range(len(owners) - len(needle) + 1):
        window = owners[start : start + len(needle)]
        if "".join(char for _, char in window) == needle:
            expected.add((window[0][0], window[-1][0]))
    assert reference_match_lines(
        lines, original="", shown=(), image_texts=(needle,), min_span_bytes=len(needle)
    ) == frozenset(expected)


ZH = RetrievedConcept("zh_cat", "红猫", "红色的猫身材小巧毛发柔软，喜欢在沙发上睡觉。")
TH = RetrievedConcept("th_cat", "แมวแดง", "แมวสีแดงตัวเล็กขนนุ่มชอบนอนบนโซฟาในห้องนั่งเล่น")
JA = RetrievedConcept(
    "ja_cat", "赤猫", "赤い猫は小柄で毛がやわらかく、ソファの上で眠るのが好きです。"
)
VI = RetrievedConcept("vi_pho", "Phở bò", "Phở bò là món súp bún thịt bò nổi tiếng của Hà Nội.")
EN = RetrievedConcept(
    "en_ben", "Big Ben", "Big Ben is the nickname of the Great Bell in the clock tower."
)
ORIGINAL = "a pet at home"
_VI_COPY = "Pho bo la mon sup bun thit bo noi tieng cua Ha Noi"
_GREEK = RetrievedConcept("x_id", "name", "Ώρα Μαΐου")
_CAFE = RetrievedConcept("x_id", "name", "café")

FOLD_CASES = (
    ("vietnamese-exact", VI, VI.description, "a bowl", 24, True),
    ("vietnamese-accent-dropped", VI, _VI_COPY, "a bowl", 24, True),
    ("unrelated", VI, "A bicycle beside a lake", "a bowl", 24, False),
    (
        "greek-canonical",
        _GREEK,
        unicodedata.normalize("NFD", _GREEK.description),
        "scene",
        16,
        True,
    ),
    ("greek-accent-variant", _GREEK, unicodedata.normalize("NFD", "ωρα Μαίου"), "scene", 16, True),
    ("at-folded-byte-edge", _CAFE, "cafe", "other", 4, True),
    ("below-folded-byte-edge", _CAFE, "cafe", "other", 5, False),
    ("old-width-retained", _CAFE, "café", "other", 5, True),
    ("old-original-collision", _CAFE, "café", "cafe", 4, True),
    ("old-name-collision", RetrievedConcept("x_id", "cafe", "café"), "café", "other", 4, True),
    ("new-original-exemption", _CAFE, "cafe", "cafè", 4, False),
    ("new-name-exemption", RetrievedConcept("x_id", "cafè", "café"), "cafe", "other", 4, False),
)


def carries(
    prompt: str, concept: RetrievedConcept, *, original: str = ORIGINAL, k: int = K
) -> bool:
    return carries_reference_text(prompt, original=original, shown=(concept,), min_span_bytes=k)


@pytest.mark.parametrize(
    ("concept", "prompt", "original", "minimum", "expected"),
    [case[1:] for case in FOLD_CASES],
    ids=[case[0] for case in FOLD_CASES],
)
def test_accent_fold_preserves_refusals_and_adds_matches(
    concept: RetrievedConcept, prompt: str, original: str, minimum: int, expected: bool
) -> None:
    assert carries(prompt, concept, original=original, k=minimum) is expected


def test_accent_fold_works_with_a_one_shot_concept_iterator() -> None:
    assert carries_reference_text(
        _VI_COPY, original=ORIGINAL, shown=iter((EN, VI)), min_span_bytes=K
    )


# ----------------------------------------------------------------------------- the three bypasses


@pytest.mark.parametrize(
    ("concept", "prompt"),
    [
        (ZH, "一只红色的猫身材小巧毛发柔软坐在沙发上"),
        (TH, "ภาพแมวสีแดงตัวเล็กขนนุ่มชอบนอนบนโซฟาบนพื้น"),
        (JA, "赤い猫は小柄で毛がやわらかくソファに座る"),
        (VI, "Một tô Phở bò là món súp bún thịt bò nổi tiếng của Hà Nội trên bàn"),
        (EN, "a photo. Big Ben is the nickname of the Great Bell, at dusk"),
        # Mixed scripts: the copy sits inside text of two other scripts.
        (ZH, "A cat. 红色的猫身材小巧毛发柔软 ภาพ"),
    ],
)
def test_a_copied_clause_is_caught_in_every_script_without_word_boundaries(
    concept: RetrievedConcept, prompt: str
) -> None:
    assert carries(prompt, concept)


@pytest.mark.parametrize(
    "variant",
    [
        "Big Ben is the nickname of the Great Bell",
        "BIG BEN IS THE NICKNAME OF THE GREAT BELL",
        "Big Ben - is the nickname, of the Great Bell!",
        "Big　Ben is\tthe\nnickname of the  Great Bell",
        "Ｂｉｇ Ｂｅｎ ｉｓ ｔｈｅ ｎｉｃｋｎａｍｅ ｏｆ ｔｈｅ Ｇｒｅａｔ Ｂｅｌｌ",
        "Big​ Ben is the nick‍name of the Great Bell",
        "(Big)(Ben)(is)(the)(nickname)(of)(the)(Great)(Bell)",
    ],
)
def test_punctuation_width_case_and_invisible_variants_of_a_copy_are_caught(variant: str) -> None:
    assert carries(f"a tower. {variant}, at dusk", EN)


@pytest.mark.parametrize("form", ["NFC", "NFD", "NFKC", "NFKD"])
def test_a_normalization_form_variant_of_a_copy_is_caught(
    form: Literal["NFC", "NFD", "NFKC", "NFKD"],
) -> None:
    copied = "Phở bò là món súp bún thịt bò nổi tiếng của Hà Nội"

    assert carries(unicodedata.normalize(form, f"một tô. {copied} trên bàn"), VI)
    assert carries(
        "tô. " + copied, RetrievedConcept("c", "x", unicodedata.normalize(form, VI.description))
    )


def test_only_the_text_the_model_was_shown_counts() -> None:
    long = RetrievedConcept(
        "alpha_c", "Name", "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda"
    )
    shown = RetrievedConcept(long.concept_id, long.name, long.description[:30])
    tail = "zeta eta theta iota kappa lambda"

    # Cut at 30 characters ("alpha beta gamma delta epsilon"): the first clause was shown.
    assert shown.description == "alpha beta gamma delta epsilon"
    assert carries("see alpha beta gamma delta epsilon here", shown)
    # Text after the cut was never shown, so repeating it is not a copy of what the model saw.
    assert not carries(f"see {tail} here", shown)
    # The same prompt is a copy of the full description.
    assert carries(f"see {tail} here", long)


# ------------------------------------------------------------------------ false-positive guard


@pytest.mark.parametrize(
    ("concept", "prompt"),
    [
        (VI, "Một tô phở bò nóng hổi trên bàn gỗ"),
        (VI, "phở bò"),
        (EN, "Big Ben at dusk, the nickname stays on the clock"),
        (EN, "a photo of Big Ben"),
        (ZH, "一只红色的猫坐在沙发上睡觉"),
        (TH, "แมวสีส้มนั่งอยู่บนเก้าอี้"),
        (JA, "赤い猫がソファの上にいる"),
        (EN, "the great bell and the clock tower"),
    ],
)
def test_naming_the_concept_or_using_short_common_words_is_not_a_leak(
    concept: RetrievedConcept, prompt: str
) -> None:
    assert not carries(prompt, concept)


def test_text_the_user_wrote_is_never_a_leak() -> None:
    copied = "红色的猫身材小巧毛发柔软"

    assert not carries(f"一只{copied}坐在沙发上", ZH, original=f"请画{copied}")
    assert carries(f"一只{copied}坐在沙发上", ZH, original="请画一只猫")


def test_the_concept_name_is_never_a_leak_even_when_it_is_long() -> None:
    name = "The Great Clock Tower of the Palace of Westminster"
    concept = RetrievedConcept("tower_c", name, name + " stands beside the river Thames in London.")

    assert not carries(f"a photo of {name}", concept)
    assert carries(f"a photo of {name} stands beside the river Thames", concept)


def test_a_description_shorter_than_the_span_cannot_leak_by_span() -> None:
    short = RetrievedConcept("cat", "Cat", "A domestic cat.")

    assert not carries("a domestic cat on a sofa", short)
    assert carries("a domestic cat on a sofa", short, k=len("adomesticcat"))


@pytest.mark.parametrize(
    ("concept_id", "prompt", "original", "expected"),
    [
        ("pho_bo", "steaming pho_bo at a stall", ORIGINAL, True),
        ("pho_bo", "STEAMING PHO_BO.", ORIGINAL, True),
        # A neighbouring CJK or Thai letter does not hide an id.
        ("pho_bo", "一碗pho_bo汤", ORIGINAL, True),
        ("pho_bo", "ชามpho_boร้อน", ORIGINAL, True),
        ("pho_bo", "steaming pho_bo at a stall", "a bowl of pho_bo", False),
        # Another token that merely contains the id is not the id.
        ("pho_bo", "xpho_boy", ORIGINAL, False),
        ("cat_1", "cat_12 on a mat", ORIGINAL, False),
        # An all-letter id is an ordinary word.
        ("cat", "a cat on a sofa", ORIGINAL, False),
    ],
)
def test_a_non_alphabetic_id_is_matched_as_a_token(
    concept_id: str, prompt: str, original: str, expected: bool
) -> None:
    concept = RetrievedConcept(concept_id, "Name", "")

    assert carries(prompt, concept, original=original) is expected


def test_the_span_length_must_be_a_positive_integer() -> None:
    for bad in (0, -1, 1.5, True, "24"):
        with pytest.raises(ValueError, match="min_span_bytes"):
            carries_reference_text(
                "a",
                original="b",
                shown=(EN,),
                min_span_bytes=bad,  # type: ignore[arg-type]
            )


@pytest.mark.parametrize("value", [None, 0, 24.0, "24", True])
def test_profile_refuses_missing_or_invalid_leak_span(value: object) -> None:
    payload = dict(SETTINGS)
    diagnostic = "reference_leak_min_span_bytes"
    if value is None:
        del payload["reference_leak_min_span_bytes"]
        diagnostic = "merged_vlm must declare every setting explicitly"
    else:
        payload["reference_leak_min_span_bytes"] = value

    with pytest.raises(ValidationError, match=diagnostic) as error:
        MergedVlmSettings.model_validate(payload)
    if value is None:
        assert "reference_leak_min_span_bytes" not in error.value.errors()[0]["input"]


def test_a_larger_span_length_admits_what_a_smaller_one_refuses() -> None:
    prompt = "a photo. Big Ben is the nickname of the Great Bell, at dusk"

    assert carries(prompt, EN, k=24)
    assert not carries(prompt, EN, k=500)


# ----------------------------------------------------------------------------- properties

# Scripts that matter: Latin with Vietnamese marks, Cyrillic is kept apart as the neutral
# separator alphabet, CJK ideographs, kana, Thai letters and marks, Greek, Arabic, digits.
LATIN = (
    "abcdefghijklmnopqrstuvwxyzáàảãạăắằẳẵặâấầẩẫậđéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ"
)
CJK = "红色的猫身材小巧毛发柔软喜欢在沙发上睡觉赤い猫は小柄で毛がやわらかく好きです水山火木金土日月"
THAI = "แมวสีแดงตัวเล็กขนนุ่มชอบนอนบนโซฟาในห้องนั่งเล่นกินข้าว"
OTHER = "αβγδεζηθικλμνξοπρστυφχψωابتثجحخدذرزسشصضطظعغ0123456789"
SCRIPTS = LATIN + CJK + THAI + OTHER
SEPARATORS = "ЖФЩЯЮЪЫЭшщъыэюя"
# A name and an original prompt outside the description alphabet exempt nothing.
NAME = "Ъ"
NOISE = " \t\n.,;:!?-_()[]{}\"'/\\|*#·、。，　​‍ "


@given(
    description=st.text(alphabet=SCRIPTS, min_size=1, max_size=48),
    original=st.text(alphabet=SCRIPTS, max_size=24),
    name=st.text(alphabet=SCRIPTS, min_size=1, max_size=24),
    minimum=st.integers(min_value=1, max_value=32),
)
def test_property_the_old_description_predicate_implies_refusal(
    description: str, original: str, name: str, minimum: int
) -> None:
    folded_original, folded_name = letters_only(original), letters_only(name)
    legacy_spans = minimal_spans(letters_only(description), minimum)
    assume(any(span not in folded_original and span not in folded_name for span in legacy_spans))
    concept = RetrievedConcept("x_id", name, description)
    assert carries(description, concept, original=original, k=minimum)


def _size(text: str) -> int:
    return len(letters_only(text).encode())


def _cut(text: str, start: int, minimum: int) -> str | None:
    """The shortest span of ``text`` from ``start`` with at least ``minimum`` folded bytes."""

    for end in range(start + 1, len(text) + 1):
        if _size(text[start:end]) >= minimum:
            return text[start:end]
    return None


def _noisy(span: str, noise: list[str]) -> str:
    """The span with punctuation, spacing and invisible characters between its characters."""

    pieces: list[str] = []
    for index, char in enumerate(span):
        pieces.append(char)
        pieces.append(noise[index % len(noise)] if noise else "")
    return "".join(pieces)


@settings(max_examples=250, deadline=None)
@given(
    description=st.text(alphabet=SCRIPTS, min_size=8, max_size=90),
    minimum=st.integers(min_value=1, max_value=30),
    start=st.integers(min_value=0, max_value=89),
    prefix=st.text(alphabet=SEPARATORS + NOISE, max_size=12),
    suffix=st.text(alphabet=SEPARATORS + NOISE, max_size=12),
    noise=st.lists(st.sampled_from(NOISE), min_size=0, max_size=4),
    form=st.sampled_from(["NFC", "NFD", "NFKC"]),
    upper=st.booleans(),
)
def test_property_any_long_enough_span_of_the_description_is_caught(
    description: str,
    minimum: int,
    start: int,
    prefix: str,
    suffix: str,
    noise: list[str],
    form: Literal["NFC", "NFD", "NFKC"],
    upper: bool,
) -> None:
    assume(start < len(description))
    span = _cut(description, start, minimum)
    assume(span is not None)
    assert span is not None
    copy = _noisy(unicodedata.normalize(form, span.upper() if upper else span), noise)
    concept = RetrievedConcept("x_id", NAME, description)

    assert carries_reference_text(
        prefix + copy + suffix, original=NAME, shown=(concept,), min_span_bytes=minimum
    )


@settings(max_examples=250, deadline=None)
@given(
    description=st.text(alphabet=SCRIPTS, min_size=8, max_size=90),
    minimum=st.integers(min_value=2, max_value=40),
    start=st.integers(min_value=0, max_value=89),
    around=st.text(alphabet=SEPARATORS, min_size=1, max_size=6),
)
def test_property_a_span_shorter_than_the_threshold_is_never_a_leak(
    description: str, minimum: int, start: int, around: str
) -> None:
    assume(start < len(description))
    end = start
    while end < len(description) and _size(description[start : end + 1]) < minimum:
        end += 1
    span = description[start:end]
    assert _size(span) < minimum
    concept = RetrievedConcept("x_id", NAME, description)

    assert not carries_reference_text(
        around + span + around, original=NAME, shown=(concept,), min_span_bytes=minimum
    )


@settings(max_examples=250, deadline=None)
@given(
    description=st.text(alphabet=SCRIPTS, min_size=8, max_size=90),
    minimum=st.integers(min_value=1, max_value=30),
    start=st.integers(min_value=0, max_value=89),
    around=st.text(alphabet=SEPARATORS, min_size=1, max_size=6),
    extra=st.integers(min_value=0, max_value=12),
)
def test_property_text_the_user_wrote_is_never_a_leak(
    description: str, minimum: int, start: int, around: str, extra: int
) -> None:
    assume(start < len(description))
    span = _cut(description, start, minimum)
    assume(span is not None)
    assert span is not None
    copy = span + description[start + len(span) : start + len(span) + extra]
    concept = RetrievedConcept("x_id", NAME, description)

    assert not carries_reference_text(
        around + copy + around, original=copy, shown=(concept,), min_span_bytes=minimum
    )


@settings(max_examples=200, deadline=None)
@given(
    text=st.text(alphabet=SCRIPTS + NOISE + SEPARATORS, max_size=60),
    minimum=st.integers(min_value=1, max_value=40),
)
def test_property_minimal_spans_are_long_enough_and_start_every_longer_span(
    text: str, minimum: int
) -> None:
    folded = letters_only(text)
    spans = minimal_spans(folded, minimum)

    for span in spans:
        assert len(span.encode()) >= minimum
        assert span in folded
    for start in range(len(folded)):
        if len(folded[start:].encode()) >= minimum:
            assert any(folded[start:].startswith(span) for span in spans)


@settings(max_examples=200, deadline=None)
@given(text=st.text(max_size=80))
def test_property_letters_only_keeps_no_punctuation_separator_or_control(text: str) -> None:
    kept = letters_only(text)

    assert all(unicodedata.category(char)[0] in {"L", "N", "M"} for char in kept)
    assert letters_only(kept) == kept
    assert letters_only(unicodedata.normalize("NFD", text)) == letters_only(text)
