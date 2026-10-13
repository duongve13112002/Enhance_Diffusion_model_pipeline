"""R3-COUNT-READING: the per-language word-numeral readers (decisions 298e, 299d).

Every reader reads each number of its range back as that number, from an independently
written oracle (``spelling_oracles``), and any other number contradicts it. Words that read
two ways (articles, ``elf``/``once``, multipliers, other cases, Thai false prefixes) are skipped
and never become a value (fail closed, I2).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.count_claims import ClaimKind, CountClaim
from image_correction.count_numerals import (
    SUPPORTED_LANGUAGES,
    WORD_READERS,
    read_word_numerals,
)
from image_correction.count_observation import (
    application_count,
    contradicts_claim,
    read_numerals,
    text_numerals,
)
from tests.unit.spelling_oracles import RANGES, SPELLERS

# Test-only: spellings that read two ways or are an article, so the reader skips them.
# language -> {number: spelling}; they must never yield a wrong value.
_SKIPPED = {
    "de": {11: "elf"},
    "es": {11: "once"},
    "pt": {1: "um"},
    "fr": {1: "un", 6: "six"},  # "six" is English "six": the English reader owns the word
}
_COUNTER = {"th": " ตัว", "ko": " 마리"}
_NOUNS = ("", " cats", " gatos on the table", ", each with a hat")


def _exact(number: int) -> CountClaim:
    return CountClaim(ClaimKind.EXACT, number, number)


def test_the_supported_set_lists_every_reader_and_nothing_else() -> None:
    languages = set(SUPPORTED_LANGUAGES)
    assert languages == {"en", "digits", "han", *WORD_READERS}
    assert set(WORD_READERS) == set(SPELLERS) == set(RANGES)
    assert all(SUPPORTED_LANGUAGES.values())
    assert COUNT_VALUE_MAX == 999


@pytest.mark.parametrize("code", sorted(SPELLERS))
@given(data=st.data())
def test_property_every_number_reads_back_as_itself_and_any_other_contradicts(
    code: str, data: st.DataObject
) -> None:
    number = data.draw(st.sampled_from(RANGES[code]))
    other = data.draw(st.integers(min_value=0, max_value=COUNT_VALUE_MAX))
    spelling = data.draw(st.sampled_from(SPELLERS[code](number)))
    capital = data.draw(st.booleans())
    noun = _COUNTER[code] if code in _COUNTER else data.draw(st.sampled_from(_NOUNS))
    if capital:
        spelling = spelling[:1].upper() + spelling[1:]
    text = spelling + noun
    reading = read_word_numerals(text)
    if _SKIPPED.get(code, {}).get(number) == spelling.lower():
        # Skipped words never read as another number (fail closed).
        assert set(reading.values) <= {number}
        return
    assert set(reading.values) == {number}
    assert reading.complete
    assert text_numerals(text) is not None
    assert not contradicts_claim(text, _exact(number))
    if other != number:
        assert contradicts_claim(text, _exact(other))
        assert application_count(text) in (number, None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Known-answer anchors, one per language, independent of the oracle above.
        ("hai con mèo", (2,)),
        ("hai mươi mốt chiếc cốc", (21,)),
        ("dua kucing", (2,)),
        ("dua puluh lima kucing", (25,)),
        ("два кота", (2,)),
        ("двадцать одна кошка", (21,)),
        ("drei Katzen", (3,)),
        ("einundzwanzig Katzen", (21,)),
        ("dos gatos", (2,)),
        ("veintiún gatos", (21,)),
        ("treinta y tres gatos", (33,)),
        ("três gatos", (3,)),
        ("vinte e cinco gatos", (25,)),
        ("tre gatti", (3,)),
        ("ventotto gatti", (28,)),
        ("trois chats", (3,)),
        ("quatre-vingt-dix-sept chats", (97,)),
        ("septante chats", (70,)),
        ("แมวสามตัว", (3,)),
        ("แมวยี่สิบเอ็ดตัว", (21,)),
        ("고양이 세 마리", (3,)),
        ("고양이 스무 마리", (20,)),
        ("ねこがふたつ", (2,)),
        ("ねこがふたり", (2,)),
    ],
)
def test_known_answers(text: str, expected: tuple[int, ...]) -> None:
    assert read_word_numerals(text).values == expected


@pytest.mark.parametrize(
    "text",
    [
        "a cat",
        "un chat",
        "une chatte",
        "ein Hund",
        "eine Katze",
        "um gato",
        "una gata",
        "un gatto",
        "one of the cats",
        # Not a number in these readers: ordinals, other series, other languages.
        "первый кот",
        "erste Katze",
        "primero",
        "drie appels",
        "tři kočky",
        "trzy koty",
    ],
)
def test_articles_ordinals_and_unsupported_languages_read_nothing(text: str) -> None:
    assert read_word_numerals(text).values == ()


@pytest.mark.parametrize(
    "text",
    [
        "elf Katzen",
        "once gatos",
        "zwei Dutzend Eier",
        "dos docenas de huevos",
        "deux douzaines d'œufs",
        "due dozzine",
        "duas dúzias",
        "ein Paar Schuhe",
        "двух котов",
        "трёх котов",
        "สามีมีแมว",
        "เก้าอี้สามตัว",
    ],
)
def test_ambiguous_words_multipliers_and_other_cases_make_the_reading_incomplete(
    text: str,
) -> None:
    reading = read_word_numerals(text)
    assert not reading.complete or reading.values == ()
    assert text_numerals(text) is None or reading.values == ()


@pytest.mark.parametrize(
    ("text", "values"),
    [
        # Shared words inside another language's compound belong to that compound.
        ("treinta y uno gatos", (31,)),
        ("soixante-et-onze chats", (71,)),
        ("soixante-quatorze chats", (74,)),
        ("vinte e cinco gatos", (25,)),
        ("cento gatti", (100,)),
        # English compounds keep their own parts out of the other readers ("six").
        ("five hundred and fifty-six cats", (556,)),
        ("sixty six cats", (66,)),
    ],
)
def test_a_word_inside_a_longer_numeral_is_not_read_again(
    text: str, values: tuple[int, ...]
) -> None:
    assert read_numerals(text).values == values
    assert read_numerals(text).complete


def test_readers_are_independent_each_numeral_counts_on_its_own() -> None:
    # I2: a text with two numerals in two languages reads both, so a count of either only
    # stands where the image shows exactly that number.
    text = "drei Katzen und deux chats"
    assert read_word_numerals(text).values == (3, 2)
    assert contradicts_claim(text, _exact(3))
    assert contradicts_claim(text, _exact(2))
    assert application_count(text) is None


def test_a_digit_and_a_foreign_word_numeral_must_agree() -> None:
    assert application_count("3 gatos y tres perros") == 3
    assert application_count("3 gatos y dos perros") is None
    assert contradicts_claim("3 gatos y dos perros", _exact(3))


@pytest.mark.parametrize("code", sorted(SPELLERS))
def test_every_number_of_every_range_reads_back_through_the_whole_reading(code: str) -> None:
    # Exhaustive companion of the property: the combined reading (English, digit, Han and
    # every foreign reader) of each spelling is exactly that number, so no reader's word
    # reads inside another language's compound.
    for number in RANGES[code]:
        for spelling in SPELLERS[code](number):
            if _SKIPPED.get(code, {}).get(number) == spelling:
                continue
            text = spelling + (_COUNTER.get(code) or " cats")
            reading = read_numerals(text)
            assert set(reading.values) == {number}, text
            assert reading.complete, text
