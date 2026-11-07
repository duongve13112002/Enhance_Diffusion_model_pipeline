"""Marked Vietnamese syllables and the English skeleton cues (R3-GATE-ACCENT).

Invariant under test (``generation_keyword_gate._accent_exempt``), an allowlist: a token
escapes the English-table reading of its ASCII skeleton only when it is a marked Vietnamese
syllable (Vietnamese letters only, at most one tone mark, on a vowel) whose skeleton is in
``_ACCENT_EXEMPT_SKELETONS`` (``ban``, ``non``). Every other token, the never-lifted
``no``/``not`` families included, is read on its skeleton as before. The oracle for the
spelling is the explicit letter table below, written out here and not taken from the
implementation. The corpus is synthetic.
"""

from __future__ import annotations

import itertools
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_keyword_gate as gate
from image_correction.auto_reference_negation import (
    clause_negation_proven,
    strict_vietnamese_syllable,
    vietnamese_syllable,
)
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

# Independent oracle: the Vietnamese letters beyond ASCII, written out. Every vowel row is the
# plain vowel's five tone variants (grave, acute, hook above, tilde, dot below), precomposed.
_TONED_ROWS = {
    "a": "àáảãạ",
    "ă": "ằắẳẵặ",
    "â": "ầấẩẫậ",
    "e": "èéẻẽẹ",
    "ê": "ềếểễệ",
    "i": "ìíỉĩị",
    "o": "òóỏõọ",
    "ô": "ồốổỗộ",
    "ơ": "ờớởỡợ",
    "u": "ùúủũụ",
    "ư": "ừứửữự",
    "y": "ỳýỷỹỵ",
}
_TONED_LETTERS = frozenset("".join(_TONED_ROWS.values()))
_VIETNAMESE_LETTERS = frozenset("ăâđêôơư") | _TONED_LETTERS


def _inventory_spelling(token: str) -> bool:
    """Oracle: every non-ASCII character is a Vietnamese letter, at most one carries a tone."""

    folded = unicodedata.normalize("NFC", unicodedata.normalize("NFKC", token).casefold())
    return (
        all(character.isascii() or character in _VIETNAMESE_LETTERS for character in folded)
        and sum(character in _TONED_LETTERS for character in folded) <= 1
    )


# Every strict spelling of ``ban`` and ``non`` that carries a Vietnamese mark: the vowel is
# a, a-breve or a-circumflex (o, o-circumflex, o-horn) with at most one tone, never plain.
_EXPECTED_ADMITTED = frozenset(
    {f"b{vowel}n" for family in "aăâ" for vowel in _TONED_ROWS[family]}
    | {f"b{vowel}n" for vowel in "ăâ"}
    | {f"n{vowel}n" for family in "oôơ" for vowel in _TONED_ROWS[family]}
    | {f"n{vowel}n" for vowel in "ôơ"}
)
_COMBINING = [
    "\N{COMBINING GRAVE ACCENT}",
    "\N{COMBINING ACUTE ACCENT}",
    "\N{COMBINING TILDE}",
    "\N{COMBINING HOOK ABOVE}",
    "\N{COMBINING DOT BELOW}",
    "\N{COMBINING CIRCUMFLEX ACCENT}",
    "\N{COMBINING BREVE}",
    "\N{COMBINING HORN}",
    "\N{COMBINING DIAERESIS}",
    "\N{COMBINING RING ABOVE}",
    "\N{COMBINING MACRON}",
    "\N{COMBINING CARON}",
    "\N{COMBINING CEDILLA}",
    "\N{COMBINING OGONEK}",
    "\N{COMBINING DOT ABOVE}",
]


def _insertions(skeleton: str) -> set[str]:
    """Every spelling of ``skeleton`` with one or two combining marks in any gap."""

    found = set()
    for count in (1, 2):
        for gaps in itertools.combinations_with_replacement(range(len(skeleton)), count):
            for marks in itertools.product(_COMBINING, repeat=count):
                letters = [[letter] for letter in skeleton]
                for gap, mark in zip(gaps, marks, strict=True):
                    letters[gap].append(mark)
                found.add("".join("".join(group) for group in letters))
    return found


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


@pytest.mark.parametrize("text", ["nỗ lực", "nò", "nõ", "nọ hat", "nôt", "nót", "no hat", "nöt"])
def test_the_core_negator_families_stay_refused(text: str) -> None:
    # Decision 282g: "no" and "not" are never exempt as a shape. R3-GATE-NOFAMILY (decision
    # 385), old: "nô lệ", "nó", "nơ đỏ", "nốt", "nở hoa", "nổ", "nợ" and "nón lá và nô lệ"
    # refused here; those seven real words are admitted now (test_generation_keyword_gate_nofamily).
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
        # A tone mark on a consonant, or stacked tone marks, is no Vietnamese spelling.
        "ba\N{LATIN SMALL LETTER N WITH ACUTE}",
        "ba\N{LATIN SMALL LETTER N WITH TILDE}",
        "ba\N{LATIN SMALL LETTER N WITH GRAVE}",
        "ba\N{LATIN SMALL LETTER N WITH DOT BELOW}",
        "ban\N{COMBINING HOOK ABOVE}",
        "b\N{COMBINING ACUTE ACCENT}an",
        "\N{LATIN SMALL LETTER B WITH DOT BELOW}an",
        "no\N{LATIN SMALL LETTER N WITH TILDE}",
        "no\N{LATIN SMALL LETTER N WITH ACUTE}",
        "\N{LATIN CAPITAL LETTER N WITH GRAVE}on",
        "ba\N{COMBINING GRAVE ACCENT}\N{COMBINING ACUTE ACCENT}n",
        "bàñ",
        "bá\N{LATIN SMALL LETTER N WITH ACUTE}",
        "Draw ba\N{LATIN SMALL LETTER N WITH ACUTE} plastic",
        "Draw ba\N{LATIN SMALL LETTER N WITH TILDE} plastic",
        "Draw no\N{LATIN SMALL LETTER N WITH TILDE}-smoker",
        "ba\N{COMBINING TILDE}\N{COMBINING TILDE}n",
        "b\N{COMBINING GRAVE ACCENT}\N{COMBINING GRAVE ACCENT}an",
        "ban\N{COMBINING DOT BELOW}\N{COMBINING ACUTE ACCENT}",
    ],
)
def test_a_look_alike_or_non_vietnamese_spelling_never_escapes(text: str) -> None:
    assert not _admitted(text), text
    assert denial_cue_spans(text), text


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
            and strict_vietnamese_syllable(word)
            and gate._skeleton(word) == skeleton
        ):
            found.append(word)
    return found


# The longest string the syllable shape can match (``ngh`` + three vowels + ``ng``); a longer
# cue cannot share its skeleton with any Vietnamese syllable, and the enumeration stays small.
_LONGEST_SYLLABLE = 8


def test_a_new_english_cue_with_a_marked_vietnamese_syllable_needs_a_review() -> None:
    # Drift guard: the English-table skeletons that some marked Vietnamese syllable shares.
    # A cue added later that joins this set fails here until its exemption is decided.
    shared = {
        cue
        for cue in _ENGLISH_TABLES
        if len(cue) <= _LONGEST_SYLLABLE and cue.isalpha() and _marked_syllables(cue)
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


def test_the_admitted_spellings_of_ban_and_non_are_exactly_the_inventory_spellings() -> None:
    # Oracle independent of the implementation: of every spelling of ``ban`` and ``non`` with
    # one or two combining marks (tone, quality and foreign marks, in every gap), the gate
    # admits exactly the explicit Vietnamese spellings, in NFC and in NFD.
    assert len(_EXPECTED_ADMITTED) == 34
    universe = _insertions("ban") | _insertions("non") | _EXPECTED_ADMITTED
    admitted = {
        unicodedata.normalize("NFC", token) for token in universe if denial_refusal(token) is None
    }
    assert admitted == _EXPECTED_ADMITTED
    for token in _EXPECTED_ADMITTED:
        assert denial_refusal(unicodedata.normalize("NFD", token)) is None, token
    assert {token for token in universe if strict_vietnamese_syllable(token)} - {
        token for token in universe if _inventory_spelling(token)
    } == set()


def test_the_strict_syllable_predicate_matches_the_letter_table() -> None:
    assert len(_TONED_LETTERS) == 60
    for row in _TONED_ROWS:
        for toned in _TONED_ROWS[row]:
            assert strict_vietnamese_syllable(f"b{toned}n"), toned
            assert strict_vietnamese_syllable(unicodedata.normalize("NFD", f"b{toned}n")), toned
    # One tone mark only, and only on a vowel; the shape check is the lax predicate's.
    assert not strict_vietnamese_syllable("b\N{COMBINING ACUTE ACCENT}an")
    assert not strict_vietnamese_syllable("báà")
    assert not strict_vietnamese_syllable("ba\N{LATIN SMALL LETTER N WITH TILDE}")
    assert vietnamese_syllable("ba\N{LATIN SMALL LETTER N WITH TILDE}")  # the lax reading


@pytest.mark.parametrize(
    "token",
    [
        "si\N{LATIN SMALL LETTER N WITH TILDE}",
        "ne\N{COMBINING GRAVE ACCENT}\N{COMBINING ACUTE ACCENT}",
        "\N{LATIN SMALL LETTER N WITH ACUTE}ie",
        "s\N{COMBINING DOT BELOW}em",
    ],
)
def test_a_foreign_negator_with_a_stray_tone_mark_still_refuses(token: str) -> None:
    # Sweep of the other ``vietnamese_syllable`` caller in the gate (foreign plain cues): the
    # lax reading let these through; a real marked syllable ("sẹm", one tone on a vowel) is
    # still matched exactly.
    assert denial_refusal(token) == NEGATION_CUE, token


@pytest.mark.parametrize(
    "text",
    [
        "ba\N{LATIN SMALL LETTER N WITH TILDE}",
        "no\N{LATIN SMALL LETTER N WITH TILDE}",
        "ba\N{COMBINING GRAVE ACCENT}\N{COMBINING ACUTE ACCENT}n nicht",
        "\N{LATIN SMALL LETTER B WITH DOT BELOW}an",
    ],
)
def test_the_clause_proof_does_not_trust_a_stray_tone_mark(text: str) -> None:
    # Sweep of the caller in ``auto_reference_negation``: a lax Vietnamese reading there only
    # ever refuses, because every token of a Vietnamese clause must be a positive word.
    assert not clause_negation_proven(text, [])


def test_every_marked_syllable_of_the_core_negators_is_refused_except_the_closed_list() -> None:
    # Old: every marked syllable of "no"/"not" refused. Now the seven real words of
    # ``_NO_FAMILY_WORDS`` are the only exceptions (decision 385).
    for skeleton in ("no", "not"):
        words = _marked_syllables(skeleton)
        assert words
        for word in words:
            if word in gate._NO_FAMILY_WORDS:
                assert denial_refusal(word) is None, word
            else:
                assert denial_refusal(word) == NEGATION_CUE, word


# Old: "nô", "nó", "nơ" and "nốt" were cue words; they are on the closed list now (decision 385).
_EXEMPT_WORDS = ("bàn", "bán", "bản", "bạn", "bẩn", "nón", "nôn", "nõn", "Nón", "BÀN")
_EXEMPT_WORDS += ("nô", "nó", "nơ", "nốt")
_PLAIN_WORDS = ("hat", "dog", "lá", "mèo", "chó", "trên", "red", "cat")
_CUE_WORDS = (
    "no",
    "not",
    "without",
    "nỗ",
    "nò",
    "nôt",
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
    assert _inventory_spelling(folded), token
    assert vietnamese_syllable(folded), token
    # Fix round 1 (F3): no listed word is an accented cue, so the table check keeps its old
    # strength for every exempt token, the closed list included.
    assert folded not in gate._ACCENTED_CUES, token
    if folded in gate._NO_FAMILY_WORDS:  # decision 385: the closed list of real words
        return
    assert gate._skeleton(folded) in _ACCENT_EXEMPT_SKELETONS, token


def test_a_trusted_planner_ledger_requests_the_hat_and_the_table() -> None:
    items: list[Item] = [
        ("event", "Vẽ nón lá trên bàn", None),
        ("entity", "nón lá", []),
        ("entity", "bàn", []),
    ]
    original, ledger = _prose("Vẽ nón lá trên bàn.", items)
    assert _requested(_set(original, ledger)) == ["nón lá", "bàn"]


def test_a_hat_the_model_states_removed_stays_out_of_the_requested_keywords() -> None:
    # G5e: the old row relied on the cue ``không`` at extraction; the model's stated polarity
    # (NEGATIVE) now withholds the removal item only, whatever the accents of the denying word:
    # the table of the same clause stays requested.
    items: list[Item] = [("entity", "Cái bàn", []), ("negative", "không có nón", [])]
    original, ledger = _prose("Cái bàn, không có nón.", items)
    assert _requested(_set(original, ledger)) == ["cái bàn"]
