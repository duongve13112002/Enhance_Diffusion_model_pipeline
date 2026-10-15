"""Marked Vietnamese syllables and the English skeleton cues (R3-GATE-ACCENT).

Invariant under test (``generation_keyword_gate._accent_exempt``), an allowlist: a token
escapes the English-table reading of its ASCII skeleton only when it is a marked Vietnamese
syllable of Latin letters whose skeleton is in ``_ACCENT_EXEMPT_SKELETONS`` (``ban``,
``non``) and that is no Vietnamese cue. Every other token, the never-lifted ``no``/``not``
families included, is read on its skeleton as before. The corpus is synthetic.
"""

from __future__ import annotations

import itertools
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_keyword_gate as gate
from image_correction.auto_reference_negation import vietnamese_syllable
from image_correction.generation_keyword_gate import (
    _ACCENT_EXEMPT_SKELETONS,
    _ENGLISH_NEGATION,
    _LIFTABLE_CUES,
    _ZERO_WORDS,
    NEGATION_CUE,
    NEVER_LIFTED_REASONS,
    ZERO_QUANTITY,
    KeywordGate,
    denial_cue_spans,
    denial_refusal,
    generation_subject_refusal,
    keyword_refusal,
)
from image_correction.generation_retrieval import GenerationKeywordSet
from image_correction.knowledge_auto_bundles import normalize_ingress_text
from tests.unit.test_generation_retrieval_attacks import Item, _prose, _set

LATIN = KeywordGate(max_characters=128, scripts=frozenset({"latin"}))
_ENGLISH_TABLES = _ZERO_WORDS | _ENGLISH_NEGATION | _LIFTABLE_CUES


def _requested(keyword_set: GenerationKeywordSet) -> list[str]:
    return [item.query for item in keyword_set.keywords if item.status == "request"]


def _admitted(text: str) -> bool:
    return denial_refusal(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Nón lá trên bàn",
        "bàn",
        "bán hàng",
        "bản đồ",
        "bạn bè",
        "nón",
        "NÓN",
        "BÀN",
        "ba\N{COMBINING GRAVE ACCENT}n",
        "no\N{COMBINING ACUTE ACCENT}n",
        "ｂàｎ",
        "b\N{ZERO WIDTH SPACE}àn",
        "b\N{ZERO WIDTH NON-JOINER}àn",
        "nôn",
        "bẩn",
        "bận",
    ],
)
def test_a_marked_vietnamese_syllable_of_ban_or_non_is_no_english_cue(text: str) -> None:
    assert denial_cue_spans(text) == (), text
    assert _admitted(text), text


def test_the_end_to_end_gate_admits_the_hat_on_the_table() -> None:
    text = "Nón lá trên bàn"
    assert keyword_refusal((text,), normalize_ingress_text(text, field="keyword"), LATIN) is None
    assert generation_subject_refusal("bàn") is None


@pytest.mark.parametrize(
    "text",
    [
        "không có nón",
        "đừng bỏ nón",
        "bàn không",
        "bàn không có ghế",
        "no hat",
        "no bàn",
        "bàn without chair",
        "Nón lá, no hat",
        "a table (bàn) with no hat",
        "bàn\N{ZERO WIDTH SPACE}no",
        "bàn nor nón",
        "bàn other than nón",
        "nón w/o bàn",
        "bàn minus nón",
    ],
)
def test_real_negation_beside_a_marked_word_still_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize("text", ["zero bàn", "0 bàn", "nón none", "bàn nobody", "bàn nil"])
def test_a_zero_quantity_beside_a_marked_word_still_refuses(text: str) -> None:
    assert denial_refusal(text) == ZERO_QUANTITY, text


@pytest.mark.parametrize(
    "text",
    ["nô lệ", "nó", "nơ đỏ", "nốt", "nở hoa", "nổ", "nợ", "nỗ lực", "nón lá và nô lệ"],
)
def test_the_core_negator_families_stay_refused(text: str) -> None:
    # Decision 282g and the PM answer to Q1: "no" and "not" are never exempt.
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "ban",
        "non",
        "non la tren ban",
        "ban plastic",
        "non-rigid",
        "BAN",
        "con cho",
        "free-reed",
    ],
)
def test_unmarked_and_english_spellings_keep_the_skeleton_reading(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "nön",  # diaeresis is no Vietnamese mark
        "nö",
        "bän",
        "bån",
        "b\N{CYRILLIC SMALL LETTER A}n",
        "b\N{CYRILLIC SMALL LETTER A}\N{COMBINING GRAVE ACCENT}n",
        "n\N{CYRILLIC SMALL LETTER O}n",
        "n\N{GREEK SMALL LETTER OMICRON}n",
        "nó\N{LATIN SMALL LETTER ENG}n",  # an unprovable letter
        "bàħn",
    ],
)
def test_a_look_alike_or_non_vietnamese_spelling_never_escapes(text: str) -> None:
    assert not _admitted(text), text


def test_a_vietnamese_cue_is_never_exempt() -> None:
    # The exemption cannot reach a marked Vietnamese cue, whatever its skeleton.
    for cue in gate._ACCENTED_CUES:
        if not cue.isascii():
            assert denial_cue_spans(cue), cue


def test_the_exemption_is_an_explicit_subset_of_the_liftable_cues() -> None:
    assert frozenset({"ban", "non"}) == _ACCENT_EXEMPT_SKELETONS
    assert _ACCENT_EXEMPT_SKELETONS <= _LIFTABLE_CUES
    assert not _ACCENT_EXEMPT_SKELETONS & (_ENGLISH_NEGATION | _ZERO_WORDS)
    for words in NEVER_LIFTED_REASONS.values():
        assert not {"ban", "non"} & words


_MARKS = {
    "a": "aàáảãạăằắẳẵặâầấẩẫậ",
    "e": "eèéẻẽẹêềếểễệ",
    "i": "iìíỉĩị",
    "o": "oòóỏõọôồốổỗộơờớởỡợ",
    "u": "uùúủũụưừứửữự",
    "y": "yỳýỷỹỵ",
    "d": "dđ",
}


def _marked_syllables(skeleton: str) -> list[str]:
    options = [_MARKS.get(letter, letter) for letter in skeleton]
    found = []
    for combo in itertools.product(*options):
        word = unicodedata.normalize("NFC", "".join(combo))
        if (
            word != skeleton
            and word.isalpha()
            and vietnamese_syllable(word)
            and gate._skeleton(word) == skeleton
        ):
            found.append(word)
    return found


def test_a_new_english_cue_with_a_marked_vietnamese_syllable_needs_a_review() -> None:
    # Drift guard: the English-table skeletons that some marked Vietnamese syllable shares.
    # A cue added later that joins this set fails here until its exemption is decided.
    shared = {
        cue for cue in _ENGLISH_TABLES if len(cue) <= 6 and cue.isalpha() and _marked_syllables(cue)
    }
    assert shared == {"no", "not", "ban", "non"}
    assert shared - _ACCENT_EXEMPT_SKELETONS == {"no", "not"}


def test_every_marked_syllable_of_the_exempt_skeletons_is_admitted() -> None:
    for skeleton in _ACCENT_EXEMPT_SKELETONS:
        words = _marked_syllables(skeleton)
        assert words
        for word in words:
            assert _admitted(word), word
            assert _admitted(f"{word} lá"), word


def test_every_marked_syllable_of_the_core_negators_is_refused() -> None:
    for skeleton in ("no", "not"):
        words = _marked_syllables(skeleton)
        assert words
        for word in words:
            assert denial_refusal(word) == NEGATION_CUE, word


_EXEMPT_WORDS = ("bàn", "bán", "bản", "bạn", "bẩn", "nón", "nôn", "nõn", "Nón", "BÀN")
_PLAIN_WORDS = ("hat", "dog", "lá", "mèo", "chó", "trên", "red", "cat")
_CUE_WORDS = (
    "no",
    "not",
    "without",
    "nô",
    "nó",
    "nơ",
    "nốt",
    "không",
    "chưa",
    "đừng",
    "ban",
    "non",
    "free",
    "bỏ",
    "xóa",
    "zero",
    "none",
    "nothing",
    "khong",
    "cho",
    "w/o",
    "nö",
)


@given(st.lists(st.sampled_from(_EXEMPT_WORDS + _PLAIN_WORDS + _CUE_WORDS), min_size=1, max_size=6))
def test_a_text_refuses_exactly_when_it_holds_a_cue_word_property(words: list[str]) -> None:
    # P1 and P2: no admission outside the allowlist, and an exempt word never hides a cue.
    text = " ".join(words)
    holds_cue = any(word in _CUE_WORDS for word in words)
    assert (denial_refusal(text) is not None) == holds_cue, text


_LETTERS = st.sampled_from(
    list("abnotdeuiy")
    + list("àáảãạăâấầốôơờởợóòộ")
    + [
        "\N{CYRILLIC SMALL LETTER A}",
        "\N{CYRILLIC SMALL LETTER O}",
        "\N{GREEK SMALL LETTER OMICRON}",
        "ö",
        "ä",
        "ñ",
        "\N{LATIN SMALL LETTER ENG}",
        "\N{LATIN SMALL LETTER H WITH STROKE}",
        "\N{COMBINING ACUTE ACCENT}",
        "\N{COMBINING GRAVE ACCENT}",
        "\N{COMBINING DOT BELOW}",
    ]
)


@given(st.lists(_LETTERS, min_size=1, max_size=5).map("".join))
def test_a_cue_skeleton_token_is_admitted_only_through_the_allowlist_property(token: str) -> None:
    # P3: when a token's skeleton is an English cue and the gate admits it, it passes every
    # condition of the allowlist.
    if not _admitted(token):
        return
    folded = gate._fold(token)
    if gate._skeleton(folded) not in _ENGLISH_TABLES:
        return
    assert not folded.isascii(), token
    assert gate._skeleton(folded) in _ACCENT_EXEMPT_SKELETONS, token
    assert vietnamese_syllable(folded), token
    assert folded not in gate._ACCENTED_CUES, token


def test_a_trusted_planner_ledger_requests_the_hat_and_the_table() -> None:
    items: list[Item] = [
        ("event", "Vẽ nón lá trên bàn", None),
        ("entity", "nón lá", []),
        ("entity", "bàn", []),
    ]
    original, ledger = _prose("Vẽ nón lá trên bàn.", items)
    assert _requested(_set(original, ledger)) == ["nón lá", "bàn"]


def test_a_negated_hat_stays_out_of_the_requested_keywords() -> None:
    items: list[Item] = [
        ("event", "Vẽ bàn không có nón", None),
        ("entity", "bàn", []),
        ("entity", "nón", []),
    ]
    original, ledger = _prose("Vẽ bàn không có nón.", items)
    assert "nón" not in _requested(_set(original, ledger))
