"""R3-NAME-IDENTITY fix round 2: a dropped separator never leaves a numeral boundary ambiguous.

Fail-closed invariant under test (F6, the F2 bug class): ``name-key-v1`` drops spaces and
hyphens, so a Roman numeral that gives a letter to the previous word, or takes one from it
("Hari II" and "Har III"), keeps the same compact text. A key is never produced for the grown
reading: a Roman numeral token whose boundary could sit one character elsewhere and read as
another well-formed Roman numeral (any size, Roman letters I V X L C D M adjacent) has no key,
so of two boundary-shifted texts at most one is keyed. A worded numeral that another number
word overlaps ("Fourteen" is "Four Teen") is not keyed by the prompt side, which alone holds
the number-word table.

The Roman oracle below parses and renders numerals by value; it shares nothing with the
module's regular expression.

Labelled doubles only; nothing here is live inference or a live knowledge service.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_keywords import _CARDINAL_KEYS
from image_correction.knowledge_name_match import name_key, number_word_overlap
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_name_identity import _prose_set
from tests.unit.test_generation_retrieval import Service, _client, _keyword_set, _retrieve

_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
_STEPS = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)


def _render(value: int) -> str:
    out = ""
    for amount, text in _STEPS:
        while value >= amount:
            out += text
            value -= amount
    return out


def _value(text: str) -> int | None:
    """The value of a well-formed Roman numeral (below 4000), else None."""

    if not text:
        return None
    total = 0
    for char, following in zip(text, text[1:] + " ", strict=True):
        if char not in _VALUES:
            return None
        step = _VALUES[char]
        total += -step if step < _VALUES.get(following, 0) else step
    return total if 0 < total < 4000 and _render(total) == text else None


def test_the_roman_oracle_matches_known_values() -> None:
    assert [_value(item) for item in ("iii", "iv", "viii", "xciv", "diii", "iiii", "ixl", "")] == [
        3,
        4,
        8,
        94,
        503,
        None,
        None,
        None,
    ]


@pytest.mark.parametrize(
    "text",
    [
        # The reviewed collisions: the grown reading is refused.
        "Hari II",
        "Hal IV",
        "Hali V",
        "Basil II",
        "Alexanderv I",
        "Louisx IV",
        "Henry V Iron",
        # Roman letters beyond the gate's range on the name side (D + III, M + III, C + IV).
        "Richard III",
        "William III",
        "Edward VII",
        "Marc IV",
        "Adam II",
        "Eric XIV",
        # Mirrored and hyphenated spellings, and a mark on the adjacent letter.
        "Hari-II",
        "Hari  II",
        "Hari - II",
        "Haŕi II",
    ],
)
def test_an_ambiguous_roman_boundary_gives_no_key(text: str) -> None:
    assert name_key(text) is None


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Har III", "hariii"),
        ("Basi LII", "basilii"),
        ("Henry VI Ron", "henryviron"),
        ("Alexander VI", "alexandervi"),
        ("Pius XI", "piusxi"),
        ("Louis XIV", "louisxiv"),
        ("Henry VIII", "henryviii"),
        ("Henry III", "henryiii"),
        ("Elizabeth II", "elizabethii"),
        # A trailing word that cannot extend the numeral keeps the key.
        ("Henry VIII Crown", "henryviiicrown"),
        ("Henry VIII Dog", "henryviiidog"),
        ("Henry VIII Lion", "henryviiilion"),
        ("Henry VIII Tower", "henryviiitower"),
        ("Leonardo Di Caprio", "leonardodicaprio"),
        ("J D Salinger", "jdsalinger"),
    ],
)
def test_a_roman_boundary_no_other_numeral_can_use_keeps_its_key(text: str, key: str) -> None:
    assert name_key(text) == key


@pytest.mark.parametrize(
    ("grown", "shrunk"),
    [
        ("Hari II", "Har III"),
        ("Har III", "Hari II"),
        ("Hal IV", "Hali V"),
        ("Basil II", "Basi LII"),
        ("Henry V Iron", "Henry VI Ron"),
        ("Marc IV", "Mar CIV"),
        ("Richard III", "Richar DIII"),
    ],
)
def test_two_boundary_shifted_texts_never_both_have_a_key(grown: str, shrunk: str) -> None:
    assert name_key(grown) is None or name_key(shrunk) is None


def test_the_shrunk_reading_keeps_the_only_key_of_a_shifted_pair() -> None:
    assert name_key("Hari II") is None and name_key("Har III") == "hariii"
    assert name_key("Basil II") is None and name_key("Basi LII") == "basilii"
    assert name_key("Marc IV") is None and name_key("Mar CIV") == "marciv"


_NAME_LETTERS = st.sampled_from(list("hairlvxcdmbse"))
_SEPARATORS = st.sampled_from([" ", "-", "  ", " - "])
_CONTEXT = st.sampled_from(["", "Sir ", "King "])
_TAIL = st.sampled_from(["", " Tower", " Hall"])


@given(
    left=st.text(_NAME_LETTERS, min_size=1, max_size=5),
    number=st.integers(2, 3999),
    cut=st.integers(1, 8),
    separator=_SEPARATORS,
    head=_CONTEXT,
    tail=_TAIL,
)
def test_a_numeral_taking_letters_from_the_name_never_shares_a_key_property(
    left: str, number: int, cut: int, separator: str, head: str, tail: str
) -> None:
    """P = ``left | N`` and Q = ``left + N[:k] | N[k:]`` compact alike; at most one is keyed."""

    numeral = _render(number)
    size = cut % len(numeral)
    if size == 0 or _value(numeral[size:]) is None:
        return
    first = f"{head}{left}{separator}{numeral.upper()}{tail}"
    second = f"{head}{left}{numeral[:size]}{separator}{numeral[size:].upper()}{tail}"
    assert not (name_key(first) and name_key(second))


@given(
    right=st.text(_NAME_LETTERS, min_size=1, max_size=5),
    number=st.integers(1, 3999),
    cut=st.integers(1, 8),
    separator=_SEPARATORS,
    head=_CONTEXT,
)
def test_a_numeral_giving_letters_to_the_name_never_shares_a_key_property(
    right: str, number: int, cut: int, separator: str, head: str
) -> None:
    """P = ``N | right`` and Q = ``N + right[:k] | right[k:]`` compact alike; at most one."""

    size = cut % len(right)
    if size == 0 or _value(_render(number) + right[:size]) is None:
        return
    numeral = _render(number)
    first = f"{head}Za {numeral.upper()}{separator}{right}"
    second = f"{head}Za {(numeral + right[:size]).upper()}{separator}{right[size:]}"
    assert not (name_key(first) and name_key(second))


# Worded numerals: the prompt side refuses a number word that another one overlaps.


@pytest.mark.parametrize(
    "text",
    [
        "Apollo Fourteen",  # Four Teen
        "Apollo Eighteen",
        "Apollo Seventeen",
        "Apollo Nineteen",
        "Apollo Sixteen",
        "Route Sixty",
        "Route Seventy",
        "Route Ninety",
        "Route Sixty Six",
        "Su Nove",  # "uno" straddles the name and the numeral
        "Calle Tres",  # "tre" inside "tres"
    ],
)
def test_a_number_word_another_one_overlaps_is_ambiguous(text: str) -> None:
    assert number_word_overlap(text, _CARDINAL_KEYS)


@pytest.mark.parametrize(
    "text",
    [
        "Apollo Eleven",
        "Apollo Thirteen",
        "Henry Eight",
        "Ocean Twelve",
        "Seven Eleven",  # two number words side by side do not overlap
        "Tour Eiffel",
        "Landmark",
        "Toa Bon",
    ],
)
def test_a_number_word_nothing_overlaps_is_not_ambiguous(text: str) -> None:
    assert not number_word_overlap(text, _CARDINAL_KEYS)


def test_number_word_overlap_reads_the_words_it_is_given() -> None:
    assert number_word_overlap("Apollo Fourteen", frozenset({"four", "fourteen"}))
    assert not number_word_overlap("Apollo Fourteen", frozenset({"fourteen"}))
    assert not number_word_overlap("Apollo Fourteen", frozenset({"four"}))  # no numeral token
    assert not number_word_overlap("Apollo Fourteen", frozenset())
    assert not number_word_overlap("Apollo Fourteen", frozenset({""}))
    with pytest.raises(TypeError):
        number_word_overlap(3, frozenset({"four"}))  # type: ignore[arg-type]


def _name(text: str, **updates: Any) -> Any:
    return _prose_set(f"{text}.", [("entity", text, None)], **updates)


@pytest.mark.parametrize(
    "text", ["Apollo Fourteen", "Apollo Eighteen", "Route Sixty", "Hari II", "Richard III"]
)
def test_an_ambiguous_numeral_name_is_text_only_and_capped(text: str) -> None:
    keyword_set = _name(text)
    assert not keyword_set.requested and keyword_set.cap_reasons
    assert all(item.name_key is None and not item.waived_numbers for item in keyword_set.keywords)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Apollo Eleven", "apolloeleven"),
        ("Henry Eight", "henryeight"),
        ("Har III", "hariii"),
    ],
)
def test_an_unambiguous_numeral_name_stays_a_keyed_request(text: str, key: str) -> None:
    keyword_set = _name(text)
    (item,) = keyword_set.keywords
    assert item.status == "request" and item.name_key == key
    assert keyword_set.cap_reasons == ()


def test_the_refuse_mode_is_not_touched_by_the_boundary_guards() -> None:
    (item,) = _name("Hari II", name_numerals="refuse").keywords
    assert (item.status, item.name_key) == ("request", None)


def _retrieved(entity: str, labels: tuple[str, ...]) -> tuple[Any, Service]:
    keyword_set = _keyword_set(f"entity:{entity}")
    (item,) = keyword_set.keywords
    service = Service({item.requirement_id: [Ref("ref-1", concept_labels=labels)]})
    return _retrieve(keyword_set, lambda: _client(service)), service


@pytest.mark.parametrize(
    ("prompt", "label"),
    [
        ("Har III", "Hari II"),  # the reviewed wrong reference: Hari II sent for Har III
        ("Basi LII", "Basil II"),
        ("Hari II", "Har III"),
    ],
)
def test_a_boundary_shifted_label_never_sends_its_reference(prompt: str, label: str) -> None:
    outcome, _ = _retrieved(prompt, (label,))
    assert outcome.bundle.references == ()
    assert outcome.bundle.cap_reasons == ("query_unsupported",)


def test_the_same_spelling_still_sends_the_reference() -> None:
    outcome, service = _retrieved("Har III", ("Har III",))
    assert [item.record_id for item in outcome.bundle.references] == ["ref-1"]
    assert outcome.bundle.cap_reasons == ()
    assert service.built.bundle.keywords[0].name_key == "hariii"
