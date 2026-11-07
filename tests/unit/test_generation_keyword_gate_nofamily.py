"""Marked ``no``/``not`` syllables and letter-spaced English cues (R3-GATE-NOFAMILY).

Invariants under test (``generation_keyword_gate``), both fail-closed:

1. The never-lifted English reading of a token (skeleton ``no`` or ``not``) is dropped only
   for a closed list of seven real Vietnamese words (``_NO_FAMILY_WORDS``), matched on the
   raw token after NFC and case folding (never NFKC), and only when the token holds no
   default-ignorable character inside it. Every other spelling (fullwidth, math, circled
   ``n``; ``n<ZWSP>ốt``), homoglyph, mark order and apostrophe form keeps the cue; ``NÓ`` and
   ``Nơ`` (case) are admitted. This is a known, pinned residual: ``nó hat``, ``nơ hat`` and
   ``nô hat`` have no gate detector afterwards.
2. A run of single-letter words (any separators, zero-width characters and tokens with an
   empty skeleton, such as a lone combining mark, included) that joins to an English cue
   refuses, also inside a longer run (``a n o hat``). Benign single letters (``a``, ``I``,
   ``x``) are no cue.

The oracle for the word list is written out below and not taken from the implementation.
Vietnamese text is NFC in the source; NFD forms are derived at run time (Windows/Linux
parity). The corpus is synthetic.
"""

from __future__ import annotations

import sys
import time
import unicodedata
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_keyword_gate as gate
from image_correction.auto_reference_negation import strict_vietnamese_syllable
from image_correction.generation_keyword_gate import (
    _ENGLISH_NEGATION,
    _LIFTABLE_CUES,
    _ZERO_WORDS,
    DEIXIS,
    NEGATION_CUE,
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
ZWSP = "\N{ZERO WIDTH SPACE}"
ZWNJ = "\N{ZERO WIDTH NON-JOINER}"
ZWJ = "\N{ZERO WIDTH JOINER}"
SHY = "\N{SOFT HYPHEN}"
FULL_N = "\N{FULLWIDTH LATIN SMALL LETTER N}"
O_CIRC = "\N{LATIN SMALL LETTER O WITH CIRCUMFLEX}"
O_HORN = "\N{LATIN SMALL LETTER O WITH HORN}"

# The closed list of decision 385 (PM answer 1), spelled out; NFC.
_WORDS = ("nô", "nốt", "nơ", "nó", "nở", "nổ", "nợ")
# Marked spellings of ``no``/``not`` that are NOT on the list and stay refused.
_UNLISTED = ("nò", "nõ", "nỏ", "nọ", "nỗ", "nôt", "nót", "nổt", "nộ", "nớ", "nồ", "nợt")
_REFUSED_FAMILY_TEXT = ("nỗ lực", "nò", "nõ hat", "nỏ", "nọ", "nộ")


def _nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


def _admitted(text: str) -> bool:
    return denial_refusal(text) is None


def _requested(keyword_set: GenerationKeywordSet) -> list[str]:
    return [item.query for item in keyword_set.keywords if item.status == "request"]


# --- A: the closed list ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "nô lệ",
        "nốt nhạc",
        "cái nơ đỏ",
        "nở",
        "nổ",
        "nợ",
        "nó",
        "nở hoa",
        "nổ tung",
        "nợ nần",
        "Nốt",
        "NÔ LỆ",
        "NỐT NHẠC",
        "Cái Nơ",
        "nô" + ZWSP + " lệ",  # an invisible character beside the word, not inside it
        "nô'",  # a trailing apostrophe is stripped
        "nơi",  # skeleton ``noi``: no cue at all
        "nói",
        "nơ-ron",
        "nô-en",
        "nón lá và nô lệ",
    ],
)
def test_a_listed_word_is_no_negation_cue(text: str) -> None:
    assert _admitted(text), text
    assert denial_cue_spans(text) == (), text
    assert _admitted(_nfd(text)), text


@pytest.mark.parametrize("word", _WORDS)
def test_every_listed_word_is_admitted_in_every_spelling_form(word: str) -> None:
    for spelling in (word, _nfd(word), word.upper(), _nfd(word.upper()), word.title()):
        assert _admitted(spelling), spelling
        assert _admitted(f"cái {spelling} đỏ"), spelling
    # Old: a fullwidth ``n`` before the word was admitted (NFKC form); fix round 1 (F4) refuses it.
    assert not _admitted(FULL_N + word[1:])


def test_the_listed_words_are_exactly_the_decision_385_list() -> None:
    expected = frozenset(unicodedata.normalize("NFC", word) for word in _WORDS)
    assert expected == gate._NO_FAMILY_WORDS
    assert len(expected) == 7
    for word in expected:
        assert gate._fold(word) == word, word
        assert strict_vietnamese_syllable(word), word
        assert gate._skeleton(word) in {"no", "not"}, word
        assert gate._skeleton(word) in _ENGLISH_NEGATION, word
        assert not word.isascii(), word


def test_the_listed_words_are_a_subset_of_the_marked_spellings_of_no_and_not() -> None:
    # Drift guard: the list never holds a word outside the two core-negator skeletons, and
    # the shared-skeleton set of the English tables stays reviewed (accent test file).
    assert {gate._skeleton(word) for word in gate._NO_FAMILY_WORDS} == {"no", "not"}
    assert {"no", "not"} <= _ENGLISH_NEGATION
    assert not {"no", "not"} & _LIFTABLE_CUES
    assert not gate._NO_FAMILY_WORDS & gate._ACCENTED_CUES


@pytest.mark.parametrize("word", _UNLISTED)
def test_an_unlisted_marked_spelling_of_no_or_not_stays_refused(word: str) -> None:
    assert word not in gate._NO_FAMILY_WORDS
    for spelling in (word, _nfd(word)):
        assert denial_refusal(spelling) == NEGATION_CUE, spelling


@pytest.mark.parametrize("text", _REFUSED_FAMILY_TEXT)
def test_the_unlisted_texts_refuse(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    ["no hat", "NO", "No.", "not red", "Not", "no", "nOt", "not", "NOT HAT", "No, hat"],
)
def test_ascii_no_and_not_refuse_in_every_case(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "nö hat",
        "nöt",
        "nǒ",
        "nȯ",
        "ńo",
        "ṅo",
        "ṇo",
        "n\N{COMBINING CIRCUMFLEX ACCENT}o",  # the mark sits on the consonant
        "nô\N{COMBINING ACUTE ACCENT}",  # stacked tones
        "no\N{COMBINING ACUTE ACCENT}\N{COMBINING GRAVE ACCENT}",
        "no\N{COMBINING ACUTE ACCENT}\N{COMBINING CIRCUMFLEX ACCENT}t",  # reversed mark order
        "n\N{GREEK SMALL LETTER OMICRON} hat",
        "n\N{GREEK SMALL LETTER OMICRON WITH TONOS}",
        "n\N{CYRILLIC SMALL LETTER O}",
        "n\N{CYRILLIC SMALL LETTER O}\N{COMBINING ACUTE ACCENT}",
        "n\N{LATIN SMALL LETTER OPEN O}",
        "n\N{LATIN SMALL LETTER O WITH STROKE}",
        "ⁿᵒ",
        "ⓝⓞ",
        FULL_N + "\N{FULLWIDTH LATIN SMALL LETTER O}",
        "n" + ZWSP + "o",
        "n" + SHY + "o",
        "n" + ZWNJ + "o",
        "n" + ZWJ + "o",
        "no^ hat",
        "no6",
        "no1",
        "no2",
        "nô^ hat" + " no",
    ],
)
def test_a_look_alike_or_stray_mark_spelling_never_escapes(text: str) -> None:
    assert not _admitted(text), text
    assert denial_cue_spans(text), text


@pytest.mark.parametrize(
    "text",
    [
        "n\N{ARMENIAN SMALL LETTER OH}",
        "\N{GREEK SMALL LETTER NU}ô",
        "\N{CYRILLIC SMALL LETTER EN}ô",
        "\N{CYRILLIC SMALL LETTER EN}\N{CYRILLIC SMALL LETTER O}",
    ],
)
def test_a_look_alike_of_another_skeleton_is_no_cue_but_the_script_gate_refuses_it(
    text: str,
) -> None:
    # Measured baseline, unchanged: the skeleton step reads Greek nu as ``v``, Cyrillic en as
    # ``h`` and the Armenian letter as nothing, so these are no ``no`` token. The mixed-script
    # keyword gate refuses them (the pre-mortem expected a denial refusal; it was not measured).
    assert _admitted(text), text
    assert (
        keyword_refusal((text,), normalize_ingress_text(text, field="keyword"), LATIN) is not None
    ), text


@pytest.mark.parametrize(
    "text",
    [
        "nó't",
        "nơ't",
        "n'ô",
        "n\N{RIGHT SINGLE QUOTATION MARK}ơ",
        "no't",
        "no'",
        "n\N{MODIFIER LETTER APOSTROPHE}ô",
    ],
)
def test_an_apostrophe_form_is_no_syllable(text: str) -> None:
    assert not _admitted(text), text


@pytest.mark.parametrize(
    "text",
    [
        "n" + ZWSP + O_CIRC,
        "n" + ZWNJ + O_HORN,
        "n" + SHY + O_CIRC,
        "n " + O_CIRC,
        "n-" + O_CIRC,
    ],
)
def test_a_separator_between_the_letters_of_a_listed_word_refuses(text: str) -> None:
    # Documented over-refusal: the split view reads ``n`` and ``ô`` as two single letters,
    # which join to ``no``; a zero-width character inside a word is not told from the evasion.
    assert not _admitted(text), text
    assert denial_cue_spans(text), text


@pytest.mark.parametrize(
    "text",
    [
        FULL_N + "ô",
        FULL_N + "ốt",
        FULL_N + "ơ lệ",
        "\N{MATHEMATICAL BOLD SMALL N}ô",
        "\N{MATHEMATICAL SANS-SERIF SMALL N}ốt",
        "\N{CIRCLED LATIN SMALL LETTER N}ô",
        "\N{SUPERSCRIPT LATIN SMALL LETTER N}ô",
        "\N{LATIN SUBSCRIPT SMALL LETTER N}ơ",
        FULL_N + "\N{FULLWIDTH LATIN SMALL LETTER O}\N{COMBINING CIRCUMFLEX ACCENT}",
        "\N{FULLWIDTH LATIN CAPITAL LETTER N}ô",
        "n" + ZWSP + "ốt",
        "n" + ZWNJ + "ốt",
        "n" + ZWJ + "ốt",
        "n" + SHY + "ốt",
        "nố" + ZWSP + "t",
        "n" + ZWSP + "ơ",
        "n\N{WORD JOINER}ơ",
        "\N{BYTE ORDER MARK}n" + ZWSP + "ô",
        "n\N{VARIATION SELECTOR-16}ô",
        "n\N{COMBINING GRAPHEME JOINER}ô",
    ],
)
def test_a_compatibility_variant_or_an_invisible_character_inside_a_listed_word_refuses(
    text: str,
) -> None:
    # Fix round 1 (F4), old: admitted at denial level. The exemption reads the raw token
    # (NFC, case) and no token that holds a default-ignorable character inside it.
    assert denial_refusal(text) == NEGATION_CUE, text
    assert denial_refusal(_nfd(text)) == NEGATION_CUE, text
    assert denial_cue_spans(text), text


@pytest.mark.parametrize("text", ["NÓ", "Nơ", "NÔ", "NỐT", "Nợ", "nó" + ZWSP, ZWSP + "nó"])
def test_a_case_variant_or_an_outer_invisible_character_keeps_a_listed_word_admitted(
    text: str,
) -> None:
    assert _admitted(text), text
    assert _admitted(_nfd(text)), text


def test_a_trailing_apostrophe_is_stripped_before_the_list_is_read() -> None:
    assert _admitted("nô'")
    assert _admitted("nơ'" + " đỏ")


@pytest.mark.parametrize(
    "text",
    [
        "no nón",
        "not nốt",
        "nô lệ, no hat",
        "nơ without hat",
        "nốt but not red",
        "nơ none",
        "nô no",
        "no nô",
        "nô sans nơ",
        "nơ nor nó",
        "nô lệ, not nơ",
    ],
)
def test_the_exemption_is_token_local(text: str) -> None:
    assert not _admitted(text), text


@pytest.mark.parametrize(
    "text",
    ["không có nơ", "đừng vẽ nô lệ", "chẳng nốt nhạc", "chưa nở", "trừ nơ", "nó không", "chớ nổ"],
)
def test_a_vietnamese_negator_beside_a_listed_word_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize("text", ["nô 0", "0 nơ", "zero nốt", "nơ nil", "none nở", "nothing nổ"])
def test_a_zero_quantity_beside_a_listed_word_refuses(text: str) -> None:
    assert denial_refusal(text) in {ZERO_QUANTITY, NEGATION_CUE}, text
    assert not _admitted(text)


@pytest.mark.parametrize(
    "text", ["nothing", "nobody", "nowhere", "nor", "neither", "nope hat", "nonsense", "no-one"]
)
def test_longer_english_negators_stay_refused_or_unchanged(text: str) -> None:
    # Whole words only: ``nope`` and ``nonsense`` are no cue (baseline), the rest refuse.
    expected = text in {"nothing", "nobody", "nowhere", "nor", "neither", "no-one"}
    assert (not _admitted(text)) is expected, text


def test_the_documented_residual_a_listed_word_before_a_noun_has_no_gate_detector() -> None:
    # Decision 385 accepts this: ``nó hat``, ``nơ hat`` and ``nô hat`` are admitted by the
    # gate; only the planner ledger can still catch them. NOT a refusal.
    for text in ("nó hat", "nơ hat", "nô hat", "nốt hat", "nở hat"):
        assert denial_cue_spans(text) == (), text
        assert _admitted(text), text


def test_the_deixis_of_no_stays_a_reference_refusal() -> None:
    # ``nó`` (it) is Vietnamese deixis: no negation cue, but still unusable as a reference.
    text = "nó"
    assert _admitted(text)
    assert keyword_refusal((text,), normalize_ingress_text(text, field="keyword"), LATIN) == DEIXIS
    assert generation_subject_refusal("nó") == DEIXIS


@pytest.mark.parametrize("text", ["nô lệ", "nơ", "nốt nhạc", "nở hoa"])
def test_the_roster_and_keyword_paths_admit_a_listed_word(text: str) -> None:
    assert keyword_refusal((text,), normalize_ingress_text(text, field="keyword"), LATIN) is None
    assert generation_subject_refusal(text) is None


@pytest.mark.parametrize("text", ["no", "nö", "nó't", "nỗ", "no hat", "n o"])
def test_the_roster_path_reads_no_negation_spelling(text: str) -> None:
    # G5 (decision 576): the roster path read the cue tables and refused every other spelling of
    # ``no``; it now reads no negation word, so it never names a negation code. A typed NEGATIVE
    # requirement and the second reader own polarity (``test_generation_polarity_admission``).
    assert generation_subject_refusal(text) not in ("negation_cue", "zero_quantity"), text


def test_a_trusted_planner_ledger_requests_the_bow_and_withholds_the_removed_one() -> None:
    items: list[Item] = [
        ("event", "Vẽ cái nơ đỏ", None),
        ("entity", "nơ đỏ", []),
    ]
    original, ledger = _prose("Vẽ cái nơ đỏ.", items)
    assert _requested(_set(original, ledger)) == ["nơ đỏ"]
    decomposed: list[Item] = [(kind, _nfd(text), deps) for kind, text, deps in items]
    original, ledger = _prose(_nfd("Vẽ cái nơ đỏ."), decomposed)
    assert [unicodedata.normalize("NFC", q) for q in _requested(_set(original, ledger))] == [
        "nơ đỏ"
    ]
    # The model states the removal (kind NEGATIVE, polarity negative): that item is withheld
    # whatever the spelling of the word that denies it, and (G5e, per item) the girl of the same
    # clause stays requested.
    negated: list[Item] = [
        ("entity", "Cô gái", []),
        ("negative", "no nơ", []),
    ]
    original, ledger = _prose("Cô gái, no nơ.", negated)
    assert _requested(_set(original, ledger)) == ["cô gái"]


# --- B: letter spacing (pre-mortem C.4) ------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "n o hat",
        "n-o hat",
        "n.o hat",
        "n_o hat",
        "n  o hat",
        "n\to hat",
        "n\no hat",
        "N O hat",
        "n o t red",
        "n-o-t red",
        "n.o.t red",
        "w i t h o u t hat",
        "w-i-t-h-o-u-t hat",
        "b a n",
        "n o n",
        "n o n e",
        "z e r o",
        "n" + ZWSP + " o hat",
        "n " + ZWSP + "o hat",
        "n" + ZWSP + " " + ZWSP + "o hat",
        "n" + SHY + "-" + ZWJ + "o hat",
        "n\N{GREEK SMALL LETTER OMICRON}",
        "n \N{GREEK SMALL LETTER OMICRON} hat",
        "n \N{CYRILLIC SMALL LETTER O} hat",
        FULL_N + " \N{FULLWIDTH LATIN SMALL LETTER O} hat",
        "n ô",
        "n ơ hat",
        "n-ô hat",
        "n,o hat",
        "n/o hat",
        "d o n t",
        "a n o hat",  # the article does not hide the cue
        "I n o hat",
        "x n o t hat",
        "a-n-o-t hat",
        "n o​t",
    ],
)
def test_a_letter_spaced_english_cue_refuses(text: str) -> None:
    assert denial_refusal(text) is not None, text
    assert denial_cue_spans(text), text


@pytest.mark.parametrize(
    "text",
    [
        "n o\N{COMBINING SHORT SOLIDUS OVERLAY}",  # a decorated letter: folded length 2
        "n\N{COMBINING SHORT SOLIDUS OVERLAY} o\N{COMBINING SHORT SOLIDUS OVERLAY} t",
        "n ọ\N{COMBINING DIAERESIS} hat",
        "x n\N{COMBINING LONG STROKE OVERLAY} o hat",
        "w\N{COMBINING DOT ABOVE} i t h o u t",
        "N\N{COMBINING MACRON} O\N{COMBINING MACRON}",
    ],
)
def test_a_decorated_letter_inside_a_run_is_still_a_letter_of_the_run(text: str) -> None:
    # Fix round 1 (F2): the letter test reads the skeleton, not the folded length, so a
    # letter carrying a mark that has no precomposed form stays a single letter.
    assert denial_refusal(text) is not None, text
    assert denial_cue_spans(text), text


# Fix round 1 (F1): a token whose skeleton is empty (a lone combining mark, a letter of a
# script with no Latin look-alike, a CJK run) renders almost invisibly or is foreign; it must
# not end a run of single letters. Old: all of these were admitted.
_EMPTY_SKELETON_BETWEEN = (
    "n \N{COMBINING GRAVE ACCENT} o hat",
    "w \N{COMBINING GRAVE ACCENT} i \N{COMBINING GRAVE ACCENT} t "
    "\N{COMBINING GRAVE ACCENT} h \N{COMBINING GRAVE ACCENT} o "
    "\N{COMBINING GRAVE ACCENT} u \N{COMBINING GRAVE ACCENT} t",
    "b \N{COMBINING GRAVE ACCENT} a \N{COMBINING GRAVE ACCENT} n",
    "n \N{COMBINING CYRILLIC MILLIONS SIGN} o",  # Me
    "n \N{DEVANAGARI SIGN VISARGA} o",  # Mc
    "n \N{COMBINING GRAVE ACCENT} \N{COMBINING ACUTE ACCENT} o",  # two marks in a row
    "\N{COMBINING GRAVE ACCENT} n o",
    "n o \N{COMBINING GRAVE ACCENT}",
    "n" + ZWSP + "\N{COMBINING GRAVE ACCENT}" + ZWSP + "o",
    "n-\N{COMBINING GRAVE ACCENT}-o",
    "n \N{HEBREW LETTER ALEF} o",
    "n \N{HEBREW LETTER ALEF}\N{HEBREW LETTER BET} o",
    "n \N{ARMENIAN SMALL LETTER OH} o",
    "n \N{CJK UNIFIED IDEOGRAPH-4E2D} o",
    "n \N{COMBINING GRAVE ACCENT} o t",
    "a n \N{COMBINING GRAVE ACCENT} o hat",
    # U+0345 folds to the letter iota (skeleton ``i``) but is a mark, not a letter of the run.
    "z \N{COMBINING GREEK YPOGEGRAMMENI} e r o",
    "n \N{COMBINING GREEK YPOGEGRAMMENI} o",
    "\N{COMBINING GREEK YPOGEGRAMMENI} n o",
)


@pytest.mark.parametrize("text", _EMPTY_SKELETON_BETWEEN)
def test_a_token_with_an_empty_skeleton_does_not_end_a_letter_run(text: str) -> None:
    assert denial_refusal(text) is not None, text
    assert denial_cue_spans(text), text


def test_the_cue_span_of_a_run_with_an_empty_skeleton_token_covers_the_letters() -> None:
    assert denial_cue_spans("n \N{COMBINING GRAVE ACCENT} o hat") == ((0, 5),)
    # The span neither starts nor ends on the mark.
    assert denial_cue_spans("\N{COMBINING GRAVE ACCENT} n o \N{COMBINING GRAVE ACCENT}") == (
        (2, 5),
    )


@pytest.mark.parametrize(
    "text",
    [
        "hat \N{COMBINING GRAVE ACCENT} hat",
        "\N{COMBINING GRAVE ACCENT}",
        "a \N{COMBINING GRAVE ACCENT}",
        "a \N{COMBINING GRAVE ACCENT} b",
        "I \N{COMBINING GRAVE ACCENT} x",
        "Plan A \N{COMBINING GRAVE ACCENT} and B",
        "n \N{COMBINING GRAVE ACCENT} x",
        "x \N{COMBINING GRAVE ACCENT} o",
        "n \N{COMBINING GRAVE ACCENT} hat o",
        "n \N{HEBREW LETTER ALEF} hat o",
        "U.S.A.",
        "A B C",
    ],
)
def test_an_empty_skeleton_token_beside_no_cue_stays_admitted(text: str) -> None:
    assert _admitted(text), text
    assert denial_cue_spans(text) == (), text


def _combining_marks() -> list[str]:
    return [
        chr(code)
        for code in range(sys.maxunicode + 1)
        if unicodedata.category(chr(code)) in {"Mn", "Mc", "Me"}
    ]


@pytest.mark.parametrize("cue", ["no", "not", "non", "ban", "none", "without", "zero"])
def test_no_combining_mark_between_the_letters_of_an_english_cue_admits_it(cue: str) -> None:
    # Fix round 1 (F1) sweep, enumerated at run time (the universe is the platform's Unicode
    # data): every Mn, Mc and Me character as a lone token between every pair of letters.
    version = unicodedata.unidata_version
    marks = _combining_marks()
    assert len(marks) > 1000, version
    for mark in marks:
        for gap in range(1, len(cue)):
            text = " ".join(cue[:gap]) + f" {mark} " + " ".join(cue[gap:])
            assert denial_refusal(text) is not None, (version, text.encode("unicode_escape"))


# The sweep below visits all 1.1 M code points (about 137 k reach ``denial_refusal``). As one test
# it took 227 s on Windows and passed the 600 s stall kill of the Ubuntu leg, where ``--cov``
# slows it about 4.6x (CI run 41845749650). Interleaved slices (``code % SWEEP_SLICES``) cover the
# same code points, each a separate test of well under a minute even there (R3-CI-FIX11).
SWEEP_SLICES = 32


def _sweep_slice(index: int) -> range:
    return range(index, sys.maxunicode + 1, SWEEP_SLICES)


def test_the_sweep_slices_partition_every_code_point() -> None:
    seen = bytearray(sys.maxunicode + 1)
    for index in range(SWEEP_SLICES):
        for code in _sweep_slice(index):
            seen[code] += 1
    assert set(seen) == {1}  # every code point in exactly one slice


@pytest.mark.parametrize("index", range(SWEEP_SLICES))
def test_no_code_point_with_an_empty_skeleton_ends_a_letter_run(index: int) -> None:
    # Sibling sweep of F1: every code point whose own token has an empty skeleton (marks,
    # letters of scripts without a Latin look-alike, CJK) between ``n`` and ``o``.
    version = unicodedata.unidata_version
    checked = 0
    for code in _sweep_slice(index):
        if 0xD800 <= code <= 0xDFFF:
            continue
        character = chr(code)
        text = f"n {character} o"
        tokens = gate._tokens(text)
        if len(tokens) < 3 or any(
            item.skeleton and not all(unicodedata.category(c)[0] == "M" for c in item.raw)
            for item in tokens[1:-1]
        ):
            continue
        checked += 1
        assert denial_refusal(text) is not None, (version, text.encode("unicode_escape"))
    assert checked > 1000 // SWEEP_SLICES, (version, index)


def test_the_letter_spaced_cue_span_covers_exactly_the_letter_run() -> None:
    assert denial_cue_spans("n o hat") == ((0, 3),)
    assert denial_cue_spans("hat n.o") == ((4, 7),)
    assert denial_cue_spans("a n o hat") == ((2, 5),)
    assert denial_cue_spans("x n-o-t y") == ((2, 5), (2, 7))  # ``no`` inside ``not``


def test_a_letter_spaced_cue_is_never_lifted() -> None:
    cues = gate.denial_cues("b a n")
    assert cues
    assert all(key is None for _, _, key in cues)
    assert gate._denial("b a n", lambda start, end, key: True) == NEGATION_CUE
    assert gate._denial("n o hat", lambda start, end, key: True) == NEGATION_CUE


@pytest.mark.parametrize(
    "text",
    [
        "a",
        "I",
        "x",
        "a I x",
        "a hat",
        "I draw a hat",
        "Plan A and B",
        "Plan A, B and C",
        "vitamin C",
        "T-shirt",
        "a b c d e f g",
        "x y z",
        "P.S. hat",
        "J. R. hat",
        "Type A or B",
        "A-B-C",
        "Q and A",
        "N",
        "o",
        "n hat o",
        "n hat. o",
    ],
)
def test_benign_single_letters_keep_working(text: str) -> None:
    assert _admitted(text), text
    assert denial_cue_spans(text) == (), text


def test_a_single_letter_run_that_is_no_english_cue_is_admitted() -> None:
    for text in ("u r b", "a b c", "t h a t", "h a t", "d o g", "c a t"):
        assert _admitted(text), text


def test_a_multi_letter_word_breaks_a_letter_run() -> None:
    # ``n`` and ``o`` are separated by a real word: no join across it.
    assert _admitted("n hat o")
    assert _admitted("n red o")
    assert not _admitted("n o red")


SCAN_GROWTH = 4  # the large input is this many times the small one
SCAN_RATIO_LIMIT = 8.0  # linear growth costs about 4x, quadratic 16x
SCAN_CLOCK_FLOOR = 0.05  # seconds: below this the process clock (15.6 ms on Windows) is noise
SCAN_RUNS = 3  # runs per size; the minimum drops a noisy sample on a shared 2-core runner


def _scan_cost_ratio(cost: Callable[[int], float], small: int) -> float:
    """Cost of the large input over the cost of the small one (best of ``SCAN_RUNS`` per size).

    Both sizes take the minimum: a single noisy large sample read 8.1x on a linear scan against
    the 8.0 limit (R3-CI-FIX11), while a quadratic scan stays near 16x in every run.
    """

    cheap = min(cost(small) for _ in range(SCAN_RUNS))
    dear = min(cost(small * SCAN_GROWTH) for _ in range(SCAN_RUNS))
    return dear / max(cheap, SCAN_CLOCK_FLOOR)


def _cpu_seconds(text: str, expected: str | None) -> float:
    # CPU time of this process, not wall time: a loaded or coverage-traced CI runner slows a
    # linear scan by a constant factor that the ratio of two sizes cancels (R3-CI-FIX8).
    started = time.process_time()
    refusal = denial_refusal(text)
    elapsed = time.process_time() - started
    assert refusal == expected
    return elapsed


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (lambda n: "a " * (2 * n), None),
        (lambda n: "n o " * n, NEGATION_CUE),
        (lambda n: ("x " * n) + "hat", None),
    ],
    ids=["single-letters", "spaced-cue", "long-tail"],
)
def test_the_letter_run_scan_is_linear_and_fail_closed_on_big_input(
    build: Callable[[int], str], expected: str | None
) -> None:
    ratio = _scan_cost_ratio(lambda n: _cpu_seconds(build(n), expected), 3_125)
    assert ratio < SCAN_RATIO_LIMIT, f"a {SCAN_GROWTH}x input cost {ratio:.1f}x (linear: ~4x)"


def test_the_scan_ratio_check_separates_linear_from_quadratic_growth() -> None:
    assert _scan_cost_ratio(lambda n: n / 1_000, 10_000) == pytest.approx(SCAN_GROWTH)
    assert _scan_cost_ratio(lambda n: n * n / 1_000_000, 10_000) > SCAN_RATIO_LIMIT


def test_the_scan_ratio_check_ignores_one_noisy_sample() -> None:
    def spiky(spike_on: int) -> Callable[[int], float]:
        # Linear cost; the ``spike_on``-th call at the large size costs 3x (a noisy neighbour).
        calls: dict[int, int] = {}

        def cost(n: int) -> float:
            calls[n] = calls.get(n, 0) + 1
            return n / 1_000 * (3 if n > 10_000 and calls[n] == spike_on else 1)

        return cost

    for spike_on in range(1, SCAN_RUNS + 1):
        assert _scan_cost_ratio(spiky(spike_on), 10_000) == pytest.approx(SCAN_GROWTH)


def test_a_failing_letter_run_scan_never_opens_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(gate, "_spaced_letter_cues", broken)
    with pytest.raises(RuntimeError):
        denial_refusal("n o hat")
    # G5: ``keyword_refusal`` no longer runs the letter-run scan (it reads no cue), so only the
    # remaining cue table path above is exercised until step 2 deletes it.


def test_a_failing_list_check_never_opens_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(gate, "_no_family_exempt", broken)
    with pytest.raises(RuntimeError):
        denial_refusal("no hat")


def test_the_spaced_cue_table_holds_the_english_cue_tables() -> None:
    # R3-GATE-SPACED-VI (F3): the table is the skeleton union of every cue table, pinned in
    # test_generation_keyword_gate_spaced_vi.py; the English tables stay inside it.
    assert gate._SPACED_CUES >= _ZERO_WORDS | _ENGLISH_NEGATION | _LIFTABLE_CUES
    assert all(cue.isascii() and cue.isalpha() for cue in gate._SPACED_CUES)
    assert min(len(cue) for cue in gate._SPACED_CUES) >= 2


# --- C: confusable sweep and properties ------------------------------------------------


def _letters_with_skeleton(letter: str) -> list[str]:
    found = []
    for code in range(0x20, 0x2000):
        character = chr(code)
        if character.isalpha() and gate._skeleton(gate._fold(character)) == letter:
            found.append(character)
    return found


def _oracle_word(token: str) -> bool:
    # Fix round 1 (F4), old: NFKC + casefold. The exemption reads the raw spelling: NFC and
    # casefold only, so a compatibility variant of ``n`` is no listed word.
    folded = unicodedata.normalize("NFC", unicodedata.normalize("NFC", token).casefold())
    return folded in {unicodedata.normalize("NFC", word) for word in _WORDS}


def test_the_confusable_sweep_refuses_every_look_alike_except_the_listed_words() -> None:
    # N-P5: each letter of ``no``/``not`` replaced by every character whose skeleton is that
    # letter (enumerated at run time, so the Unicode data version of the platform decides the
    # universe; its version is in the failure message), alone and with one combining mark.
    version = unicodedata.unidata_version
    marks = ["", "\N{COMBINING ACUTE ACCENT}", "\N{COMBINING HOOK ABOVE}"]
    alternatives = {letter: _letters_with_skeleton(letter) for letter in "not"}
    assert all(alternatives.values()), version
    for base in ("no", "not"):
        for index, letter in enumerate(base):
            for replacement in alternatives[letter]:
                for mark in marks:
                    token = base[:index] + replacement + mark + base[index + 1 :]
                    admitted = _admitted(token)
                    if admitted:
                        assert _oracle_word(token), (version, token.encode("unicode_escape"))
                        assert unicodedata.normalize("NFC", token) != base
                        assert not token.isascii()
                    else:
                        assert not _oracle_word(token), (version, token.encode("unicode_escape"))


_VOCAB_PLAIN = ("hat", "dog", "lá", "mèo", "chó", "red", "cat", "nơi", "nón", "bàn", "nói")
_VOCAB_LISTED = (*_WORDS, "Nô", "NỐT", "Nơ")
_VOCAB_CUES = (
    "no",
    "not",
    "NO",
    "without",
    "nö",
    "nỗ",
    "nò",
    "nôt",
    "không",
    "chưa",
    "đừng",
    "ban",
    "free",
    "zero",
    "none",
    "nothing",
    "khong",
    "nó't",
    "n'ô",
    "n o",
    "n-o",
)


@given(
    st.lists(st.sampled_from(_VOCAB_PLAIN + _VOCAB_LISTED + _VOCAB_CUES), min_size=1, max_size=6)
)
def test_a_text_refuses_exactly_when_it_holds_a_cue_word_property(words: list[str]) -> None:
    # N-P1 (no new admission) and N-P3: the refusal is exactly the presence of a cue word;
    # a listed word is never one and never hides one.
    text = " ".join(words)
    holds_cue = any(word in _VOCAB_CUES for word in words)
    assert (denial_refusal(text) is not None) == holds_cue, text


@given(
    st.lists(st.sampled_from(_VOCAB_PLAIN + _VOCAB_CUES), min_size=0, max_size=5),
    st.lists(st.sampled_from(_VOCAB_LISTED), min_size=1, max_size=3),
    st.data(),
)
def test_a_listed_word_never_changes_the_verdict_of_another_token_property(
    words: list[str], listed: list[str], data: st.DataObject
) -> None:
    # N-P2 (locality): inserting listed words anywhere leaves the verdict, and the cue spans
    # of every other token, as they were.
    base = " ".join(words)
    merged = list(words)
    for word in listed:
        merged.insert(data.draw(st.integers(0, len(merged))), word)
    text = " ".join(merged)

    # The cue spans may differ only in split-view letter windows around ``n'ô`` (``n'ô n`` is
    # a spurious ``non`` that a listed word between them removes); the verdict never moves.
    assert (denial_refusal(text) is None) == (denial_refusal(base) is None), text
    assert bool(denial_cue_spans(text)) == bool(denial_cue_spans(base)), text


@given(
    st.lists(
        st.sampled_from(("no", "not", "nô", "nốt", "nơ", "nö", "hat", "nó", "without")),
        min_size=1,
        max_size=4,
    ),
    st.data(),
)
def test_an_invisible_or_apostrophe_insertion_never_turns_a_refusal_into_an_admission_property(
    words: list[str], data: st.DataObject
) -> None:
    # N-P4 (view invariance): the refusal of the plain text survives one inserted
    # default-ignorable character or apostrophe look-alike inside a token.
    text = " ".join(words)
    if _admitted(text):
        return
    index = data.draw(st.integers(0, len(words) - 1))
    word = words[index]
    position = data.draw(st.integers(1, len(word) - 1)) if len(word) > 1 else 0
    inserted = data.draw(
        st.sampled_from((ZWSP, ZWNJ, ZWJ, SHY, "'", "\N{RIGHT SINGLE QUOTATION MARK}"))
    )
    words[index] = word[:position] + inserted + word[position:]
    assert not _admitted(" ".join(words)), text


_NO_BASES = ("no", "not")
_LETTER_VARIANTS = {
    "n": ("n", "N", "\N{FULLWIDTH LATIN SMALL LETTER N}"),
    "o": (
        "o",
        "O",
        "ô",
        "ơ",
        "ó",
        "ò",
        "ö",
        "\N{GREEK SMALL LETTER OMICRON}",
        "\N{CYRILLIC SMALL LETTER O}",
        "\N{FULLWIDTH LATIN SMALL LETTER O}",
    ),
    "t": ("t", "T", "\N{FULLWIDTH LATIN SMALL LETTER T}"),
}
_MARKS = (
    "",
    "\N{COMBINING ACUTE ACCENT}",
    "\N{COMBINING HOOK ABOVE}",
    "\N{COMBINING TILDE}",
    "\N{COMBINING DOT BELOW}",
    "\N{COMBINING CIRCUMFLEX ACCENT}",
    "\N{COMBINING DIAERESIS}",
    "\N{COMBINING HORN}",
)


@st.composite
def _no_family_tokens(draw: st.DrawFn) -> str:
    base = draw(st.sampled_from(_NO_BASES))
    parts = []
    for letter in base:
        parts.append(draw(st.sampled_from(_LETTER_VARIANTS[letter])))
        parts.append(draw(st.sampled_from(_MARKS)))
        if draw(st.booleans()) and draw(st.booleans()):
            parts.append(draw(st.sampled_from(_MARKS[1:])))
    token = "".join(parts)
    return _nfd(token) if draw(st.booleans()) else token


@given(_no_family_tokens())
def test_a_no_or_not_token_loses_its_cue_exactly_when_it_is_a_listed_word_property(
    token: str,
) -> None:
    # N-P3 (exact set): the cue disappears iff the raw NFC + casefold form is on the list.
    # The Greek nu, Cyrillic o and fullwidth variants have a ``no``/``not`` skeleton, so
    # every other token still carries the cue.
    assert _admitted(token) == _oracle_word(token), token.encode("unicode_escape")


@given(
    st.lists(
        st.sampled_from(
            [
                *"abnotxI",
                "\N{COMBINING GRAVE ACCENT}",
                "\N{COMBINING CYRILLIC HUNDRED THOUSANDS SIGN}",
            ]
        ),
        min_size=2,
        max_size=8,
    )
)
def test_a_letter_run_refuses_iff_a_window_joins_to_an_english_cue_property(
    items: list[str],
) -> None:
    # Reference matcher written here: every contiguous window of two or more letters is
    # looked up in the English cue words that these seven letters can spell; separators do
    # not matter, and a lone combining mark (empty skeleton, fix round 1 F1) is no letter and
    # no break, so the reference simply leaves it out.
    # R3-GATE-SPACED-VI: every cue table counts, so the covered foreign and Vietnamese cues that
    # these seven letters can spell join the English ones ("bo", "nao", "ni", "nooit", "xoa").
    cue_words = {"no", "not", "non", "ban", "aint", "bo", "nao", "ni", "nooit", "xoa"}
    joined = "".join(item for item in items if item.isascii()).lower()
    expected = any(
        joined[i:j] in cue_words for i in range(len(joined)) for j in range(i + 2, len(joined) + 1)
    )
    for separator in (" ", "-", ".", ZWSP + " "):
        text = separator.join(items)
        assert bool(denial_cue_spans(text)) == expected, text


def test_the_platform_unicode_data_version_is_recorded() -> None:
    # Failure messages of the enumeration tests carry this version.
    assert unicodedata.unidata_version


def test_a_keyword_set_never_requests_what_the_model_states_removed_in_spaced_letters() -> None:
    # The spelling is irrelevant: the planner states the removal (NEGATIVE), whatever its letters;
    # only that item is withheld, the girl of the same clause stays requested (G5e).
    items: list[Item] = [("entity", "A girl", []), ("negative", "n o hat", [])]
    original, ledger = _prose("A girl, n o hat.", items)
    assert _requested(_set(original, ledger)) == ["a girl"]
