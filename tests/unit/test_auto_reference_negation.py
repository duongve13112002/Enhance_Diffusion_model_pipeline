"""R3-A3 attempt 2, T4: the clause-level negation allowlist.

A keyword is emitted only within the bounded positive vocabulary and denial checks.
Pure functions; no doubles. The Hypothesis properties prove that covered negation
words refuse, unknown words refuse inside and outside requirement spans, and only
explicitly listed Vietnamese words are accepted. Spans never widen the vocabulary.
"""

from __future__ import annotations

import string

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_negation import (
    ACCENTED_NEGATORS,
    FOREIGN_NEGATORS,
    POSITIVE_WORDS,
    clause_negation_proven,
    vietnamese_syllable,
)


def _whole(text: str) -> list[tuple[int, int]]:
    return [(0, len(text))]


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("de", "ein Hut ohne Federn"),
        ("de", "kein Hut"),
        ("es", "un sombrero sin plumas"),
        ("es", "sombrero jam\xe1s"),
        ("fr", "un chapeau sans plumes"),
        ("fr", "chapeau non rouge"),
        ("fr", "l'oiseau"),
        ("it", "un cappello senza piume"),
        ("it", "cappello non rosso"),
        ("pt", "um chap\xe9u sem penas"),
        ("pt", "n\xe3o um c\xe3o"),
        ("nl", "een hoed zonder veren"),
        ("id", "topi tanpa bulu"),
        ("ro", "pălărie fără pene"),
        ("tr", "şapkas\u0131z kedi"),
        ("hu", "kalap n\xe9lk\xfcl"),
        ("vi", "ngoại trừ con m\xe8o"),
        ("ru", "шляпа без перьев"),
    ],
)
def test_a_negated_clause_is_never_proven_even_inside_a_span(language: str, text: str) -> None:
    # Worst case: the whole clause lies inside an affirmative requirement span.
    assert not clause_negation_proven(text, _whole(text)), language


@pytest.mark.parametrize(
    ("text", "spans"),
    [
        ("red hat", [(0, 7)]),
        ("a red hat on the table", [(2, 9), (17, 22)]),
        ("\xe1o d\xe0i", []),
        ("một con m\xe8o đội n\xf3n đỏ", []),
        ("con g\xe0", []),
        ("người phụ nữ mặc \xe1o d\xe0i trắng", []),
        ("\xe1o hoodie đỏ", [(3, 9)]),
    ],
)
def test_affirmative_clauses_are_proven(text: str, spans: list[tuple[int, int]]) -> None:
    assert clause_negation_proven(text, spans)


@pytest.mark.parametrize(
    ("text", "spans", "reason"),
    [
        ("hat quux", [(0, 3)], "an unlisted word outside every span"),
        ("cat nu", _whole("cat nu"), "an unknown denial inside an affirmative span"),
        ("người nu", _whole("người nu"), "a syllable shape is not polarity proof"),
        ("c\xe1i n\xe0o", [], "an unlisted Vietnamese word"),
        ("一只猫", [], "CJK needs a supported grammar"),
        ("chapeau rouge", [(0, 7)], "a French word outside every span"),
        ("le chapeau", _whole("le chapeau"), "a French function word"),
        ("caf\xe9", _whole("caf\xe9"), "Latin diacritics outside Vietnamese"),
        ("hoa mai v\xe0ng", _whole("hoa mai v\xe0ng"), "an unmarked covered negator"),
        ("người bez czapki", [(0, 5)], "a non-syllable outside every span"),
        ("собака", _whole("собака"), "another script"),
    ],
)
def test_unproven_clauses_fail_closed(text: str, spans: list[tuple[int, int]], reason: str) -> None:
    assert not clause_negation_proven(text, spans), reason


@pytest.mark.parametrize(
    ("token", "syllable"),
    [
        ("\xe1o", True),
        ("d\xe0i", True),
        ("người", True),
        ("nghi\xeang", True),
        ("Trắng", True),
        ("đỏ", True),
        ("gi\xe0", True),
        ("quả", True),
        ("fără", False),
        ("pălărie", False),
        ("bez", False),
        ("hoodie", False),
        ("şapka", False),
        ("", False),
    ],
)
def test_vietnamese_syllable_shape(token: str, syllable: bool) -> None:
    assert vietnamese_syllable(token) is syllable


_NOUNS = ("hat", "cat", "sombrero", "chapeau", "hoed", "topi", "cappello", "mug")
_VIETNAMESE = (
    "\xe1o",
    "d\xe0i",
    "m\xe8o",
    "đỏ",
    "n\xf3n",
    "g\xe0",
    "người",
    "trắng",
    "đội",
    "một",
    "c\xe1i",
    "xanh",
    "con",
)


def _casing(word: str, mode: str) -> str:
    if mode == "upper":
        return word.upper()
    if mode == "title":
        return word[:1].upper() + word[1:]
    return word


@given(
    negator=st.sampled_from(sorted(FOREIGN_NEGATORS | ACCENTED_NEGATORS)),
    before=st.lists(st.sampled_from(_NOUNS + _VIETNAMESE), max_size=3),
    after=st.lists(st.sampled_from(_NOUNS + _VIETNAMESE), max_size=3),
    casing=st.sampled_from(("lower", "upper", "title")),
)
def test_a_covered_negation_word_anywhere_refuses_property(
    negator: str, before: list[str], after: list[str], casing: str
) -> None:
    text = " ".join([*before, _casing(negator, casing), *after])
    # Even when every token lies inside an affirmative span, in either clause framing.
    assert not clause_negation_proven(text, _whole(text))


@given(
    word=st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=8).filter(
        lambda value: value not in POSITIVE_WORDS
    ),
    noun=st.sampled_from(_NOUNS),
)
def test_an_unlisted_word_outside_every_span_refuses_property(word: str, noun: str) -> None:
    text = f"{noun} {word}"
    assert not clause_negation_proven(text, [(0, len(noun))])
    # Span membership never widens the language the parser knows.
    assert not clause_negation_proven(text, _whole(text))


@given(st.lists(st.sampled_from(_VIETNAMESE), min_size=1, max_size=6))
def test_explicitly_supported_vietnamese_words_are_proven_property(words: list[str]) -> None:
    text = " ".join(words)
    if text.isascii():
        # An all-ASCII clause is English-framed ("con" is also a Spanish function
        # word), so no claim is made for it here.
        return
    assert clause_negation_proven(text, [])
