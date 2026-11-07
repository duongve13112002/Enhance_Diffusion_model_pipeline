"""T-LANG-MODEL-FIRST G2d batch 1: language tags and the plain noun check, no grammar.

The language of a count reading is the planner's BCP 47 tag, compared by primary subtag; a spelled
number inside a noun rests on the planner's ``plain_noun_phrase`` field, and a digit in any script
refuses on its own. Nothing here reads a word of a prompt.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.count_observation import noun_without_numeral
from image_correction.count_qualification import (
    CountReading,
    QualifiedCountRoute,
    primary_subtag,
    tag_languages,
)

# Test-only: well-formed tags of several languages and scripts, written by hand.
TAGS = ("en", "en-GB", "vi", "zh-Hans", "zh-Hant-TW", "de-AT", "tr", "ja", "und", "pt-BR")


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (("en",), {"en"}),
        (("en-GB",), {"en"}),
        (("EN-us",), {"en"}),
        (("zh-Hans",), {"zh"}),
        (("zh-Hant-TW", "zh"), {"zh"}),
        (("de", "en"), {"de", "en"}),
        (("und",), {"und"}),
    ],
)
def test_tags_compare_by_primary_subtag(tags: tuple[str, ...], expected: set[str]) -> None:
    assert tag_languages(tags) == frozenset(expected)


@pytest.mark.parametrize(
    "tags",
    [
        (),
        ("",),
        ("english",),
        ("not a tag",),
        ("en\n",),
        ("en", "x y"),
        ("e",),
        ("en-",),
        ("en-" + "a" * 9,),
    ],
)
def test_a_missing_or_malformed_tag_names_no_language(tags: tuple[str, ...]) -> None:
    # One bad tag voids the whole set: a partly readable list is never a smaller language set.
    assert tag_languages(tags) == frozenset()


def test_a_non_string_tag_names_no_language() -> None:
    assert tag_languages((3,)) == frozenset()  # type: ignore[arg-type]


@given(
    primary=st.sampled_from(["en", "vi", "zh", "de", "tr", "ja"]),
    subtags=st.lists(st.text("abcXYZ019", min_size=1, max_size=8), max_size=3),
)
def test_a_regional_or_script_subtag_never_changes_the_language(
    primary: str, subtags: list[str]
) -> None:
    tag = "-".join([primary, *subtags])
    assert tag_languages((tag,)) == frozenset({primary})
    assert primary_subtag(tag) == primary


def route(sets: set[frozenset[str]]) -> QualifiedCountRoute:
    return QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        route_kind="vlm",
        provider_id="qwen",
        model_id="qwen35-2b",
        kinds=(),
        language_sets=frozenset(sets),
    )


def test_a_regional_tag_of_a_measured_language_is_admitted() -> None:
    measured = route({frozenset({"en"}), frozenset({"zh"})})
    assert measured.language_admitted(("en-GB",))
    assert measured.language_admitted(("zh-Hans",))
    assert measured.language_admitted(iter(("en-US",)))


def test_an_unmeasured_or_mixed_or_empty_language_is_refused() -> None:
    measured = route({frozenset({"en"})})
    assert not measured.language_admitted(("vi",))
    assert not measured.language_admitted(("en", "vi"))  # exactly a measured set, not a subset
    assert not measured.language_admitted(("und",))
    assert not measured.language_admitted(())
    assert not measured.language_admitted(("not a tag",))
    assert not route(set()).language_admitted(("en",))


def test_a_reading_without_a_tag_carries_no_language() -> None:
    reading = CountReading("total", 2, "two cups", ("cups",))
    assert reading.languages == ()
    assert not route({frozenset({"en"})}).language_admitted(reading.languages)


@pytest.mark.parametrize(
    "noun",
    ["cups", "red cup", "杯子", "tasse", "con mèo", "Čaj šálek", "mug"],
)
def test_a_plain_noun_the_planner_vouches_for_is_accepted(noun: str) -> None:
    assert noun_without_numeral(noun, plain_noun_phrase=True)


@pytest.mark.parametrize("flag", [None, False])
@pytest.mark.parametrize("noun", ["cups", "two cups", "pair of shoes", "杯子"])
def test_a_noun_the_planner_did_not_vouch_for_is_refused(noun: str, flag: bool | None) -> None:
    # A spelled number or multiplier is caught only by the planner field: no word table here.
    assert not noun_without_numeral(noun, plain_noun_phrase=flag)


@pytest.mark.parametrize(
    "noun",
    [
        "3 cups",
        "cups 3",
        "٣ أكواب",  # Arabic-Indic digit
        "३ कप",  # Devanagari digit
        chr(0xFF13) + " cups",  # fullwidth digit
        "½ cup",  # vulgar fraction (No)
        "Ⅲ cups",  # roman numeral (Nl)
        "cup²",  # superscript (No)
        "ⓧ① cup",  # enclosed digit (No)
    ],
)
def test_a_digit_of_any_script_refuses_even_a_vouched_noun(noun: str) -> None:
    assert any(unicodedata.category(character).startswith("N") for character in noun)
    assert not noun_without_numeral(noun, plain_noun_phrase=True)


@pytest.mark.parametrize("noun", ["iPhone 15", "Boeing 747", "Studio 4", "A4 paper"])
def test_an_alphanumeric_name_refuses_closed_not_with_an_error(noun: str) -> None:
    # Risk row 3 of the approach note: a model designation is refused (the count is then
    # unverifiable, as before the cutover), never a crash and never a pass.
    assert noun_without_numeral(noun, plain_noun_phrase=True) is False


@pytest.mark.parametrize("noun", ["", " ", "\t\n"])
def test_a_blank_noun_is_refused(noun: str) -> None:
    assert not noun_without_numeral(noun, plain_noun_phrase=True)


@given(st.text(max_size=24))
def test_no_numeric_character_ever_passes(text: str) -> None:
    if any(unicodedata.category(character) in {"Nd", "Nl", "No"} for character in text):
        assert not noun_without_numeral(text, plain_noun_phrase=True)
