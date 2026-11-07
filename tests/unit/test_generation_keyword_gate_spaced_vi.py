"""Letter-spaced Vietnamese and foreign negation (R3-GATE-SPACED-VI, R-239, R-050).

Invariant under test (``generation_keyword_gate``), a fail-closed allowlist: a window of two or
more words of any length (NFC or NFD, any case; single letters take any separator, longer pieces
the joinable gap class: whitespace, any dash, slash, apostrophe, middle dot, "." and "_", on the
NFKC form) whose joined ASCII skeleton equals the skeleton of ANY denial
cue of ANY cue table is a cue, never lifted; the open ``w/o`` and ``n't`` cues count spaced too.
Review R1 of this task: a cue split into pieces of any length used to leak. The only things that
free a cue word, the seven no-family words and the compound table (decisions 385, 389), free a
whole raw token at its own position, so they never apply to a spelled-out run: ``n ô`` and
``k h ô n g gian`` refuse. Benign single letters (``U S A``, ``A B C``) stay admitted; the
over-refusals the wider table adds are pinned below as accepted (a short cue spelled out as
single letters is a cue, as ``n o`` already was).

The oracle is written out here (Vietnamese lists) or recomputed without the gate's folding
helpers (accent stripping by NFD); it is not copied from the implementation. Vietnamese text is
NFC in the source, NFD forms are derived at run time (Windows/Linux parity). Synthetic corpus.
"""

from __future__ import annotations

import time
import unicodedata
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_keyword_gate as gate
from image_correction.generation_keyword_gate import (
    DENIAL_REFUSALS,
    NEGATION_CUE,
    KeywordGate,
    denial_cue_spans,
    denial_refusal,
    keyword_refusal,
    skeleton_text,
)
from image_correction.knowledge_auto_bundles import normalize_ingress_text
from tests.unit.test_generation_keyword_gate_nofamily import (
    SCAN_GROWTH,
    SCAN_RATIO_LIMIT,
    _scan_cost_ratio,
)

LATIN = KeywordGate(max_characters=256, scripts=frozenset({"latin"}))

# Every Vietnamese cue the gate knows, written out (marked, NFC) and without marks.
_VI_MARKED = (
    "không",
    "chẳng",
    "chưa",
    "đừng",
    "chớ",
    "chả",
    "vắng",
    "thiếu",
    "cấm",
    "tránh",
    "xóa",
    "xoá",
    "trừ",
    "ngoại",
    "bỏ",
    "khỏi",
    "miễn",
)
_VI_PLAIN = (
    *("khong", "chang", "chua", "dung", "vang", "thieu", "tru", "ngoai", "bo", "khoi"),
    *("mien", "ko", "hok", "xoa"),
    *("cho", "cha"),  # decision 393: the unmarked never-clear words ("chua", "tranh" too)
    "tranh",
)
# Separators the English spaced scan accepts: space, hyphen, dot and mixes of them.
_SEPARATORS = (
    (" ",),
    ("-",),
    (".",),
    (" - ",),
    (". ",),
    ("..",),
    ("  ",),
    (" ", "-", "."),
    ("-", " "),
    (".", "-", " "),
    ("_",),
    ("/",),
    (",",),
)
_FORMS = ("NFC", "NFD")


def _spell(
    word: str, separators: tuple[str, ...], *, form: str = "NFC", upper: bool = False
) -> str:
    """``word`` letter by letter: each NFC letter, in ``form``, cased, joined by the separators."""

    units = [unicodedata.normalize(form, letter) for letter in unicodedata.normalize("NFC", word)]
    if upper:
        units = [unit.upper() for unit in units]
    spelled = units[0]
    for position, unit in enumerate(units[1:]):
        spelled += separators[position % len(separators)] + unit
    return spelled


def _plain(word: str) -> str:
    """The ASCII skeleton of a table word, computed without the gate's folding helpers."""

    stripped = "".join(
        letter
        for letter in unicodedata.normalize("NFD", word.casefold().replace("đ", "d"))
        if not unicodedata.combining(letter)
    )
    return stripped


def _all_table_words() -> list[str]:
    return sorted(
        gate._ZERO_WORDS
        | gate._ENGLISH_NEGATION
        | gate._LIFTABLE_CUES
        | gate._FOREIGN_PLAIN
        | gate._ACCENTED_CUES
    )


def _names_a_negation(text: str) -> bool:
    """G5 (decision 576): the keyword gate reads no negation word, so a spelled-out or split cue
    is never refused as a negation (a structural rule may still refuse it). Whether the thing a
    cue denies earns a keyword is the planner's polarity and the judge, which does not read
    spelling at all (``test_generation_polarity_admission``)."""

    code = keyword_refusal((text,), normalize_ingress_text(text, field="keyword"), LATIN)
    return code in (NEGATION_CUE, "zero_quantity")


# --- F1: the reproduction table ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "k h ô n g có mũ",
        "k-h-o-n-g co mu",
        "c h ư a",
        "đ ừ n g vẽ mũ",
        "c h ẳ n g",
        "k o mu",
        "K H Ô N G có mũ",
        "k.h.ô.n.g",
        "k h o n g",
        "c h ớ",
        "c h ả",
        "t r ừ rượu",
        "t h i ế u",
        "x ó a",
        "x o á",
        "h o k",
    ],
)
def test_a_letter_spaced_vietnamese_cue_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text
    assert denial_cue_spans(text), text
    assert not _names_a_negation(text), text


@pytest.mark.parametrize("text", ["n o hat", "không có mũ", "khong co mu", "w i t h o u t"])
def test_the_unspaced_and_english_controls_are_unchanged(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


def test_a_spaced_vietnamese_cue_span_covers_exactly_the_letter_run() -> None:
    assert denial_cue_spans("k h ô n g có mũ") == ((0, 9),)
    assert denial_cue_spans("vẽ đ.ừ.n.g") == ((3, 10),)


def test_a_letter_spaced_vietnamese_cue_is_never_lifted() -> None:
    for text in ("c h u a", "k h o n g", "đ ừ n g", "c h o"):
        cues = gate.denial_cues(text)
        assert cues, text
        assert all(key is None for _, _, key in cues), text
        assert gate._denial(text, lambda start, end, key: True) == NEGATION_CUE, text


# --- F1: the class sweep (cue x separator x NFC/NFD x case) -----------------------------


@pytest.mark.parametrize("separators", _SEPARATORS)
def test_every_vietnamese_cue_spelled_out_refuses_in_every_form(
    separators: tuple[str, ...],
) -> None:
    checked = 0
    for word in (*_VI_MARKED, *_VI_PLAIN):
        for form in _FORMS:
            for upper in (False, True):
                spelled = _spell(word, separators, form=form, upper=upper)
                for text in (spelled, f"a {spelled} hat", f"{spelled} có mũ"):
                    assert denial_refusal(text) in DENIAL_REFUSALS, (text.encode("unicode_escape"),)
                    checked += 1
    assert checked == 3 * 2 * 2 * len((*_VI_MARKED, *_VI_PLAIN))


@pytest.mark.parametrize("separators", [(" ",), ("-",), (".",), (" ", "-", ".")])
def test_every_cue_of_every_table_spelled_out_refuses(separators: tuple[str, ...]) -> None:
    words = _all_table_words()
    assert len(words) > 250
    for word in words:
        for form in _FORMS:
            for upper in (False, True):
                spelled = _spell(word, separators, form=form, upper=upper)
                assert denial_refusal(spelled) in DENIAL_REFUSALS, spelled.encode("unicode_escape")


@pytest.mark.parametrize("separators", [(" ",), ("-",), (".",), (" ", "-", ".")])
def test_the_keyword_gate_refuses_every_spelled_vietnamese_cue(
    separators: tuple[str, ...],
) -> None:
    for word in (*_VI_MARKED, *_VI_PLAIN):
        for form in _FORMS:
            for upper in (False, True):
                spelled = _spell(word, separators, form=form, upper=upper)
                assert not _names_a_negation(spelled), spelled.encode("unicode_escape")


_SEPARATOR = st.sampled_from([item for group in _SEPARATORS for item in group])


@given(
    word=st.sampled_from(_all_table_words()),
    separators=st.lists(_SEPARATOR, min_size=1, max_size=6).map(tuple),
    form=st.sampled_from(_FORMS),
    upper=st.booleans(),
    before=st.sampled_from(["", "a ", "draw ", "I "]),
    after=st.sampled_from(["", " hat", " có mũ", "."]),
)
def test_property_a_spelled_out_cue_refuses_in_both_gates(
    word: str, separators: tuple[str, ...], form: str, upper: bool, before: str, after: str
) -> None:
    spelled = before + _spell(word, separators, form=form, upper=upper) + after
    assert denial_refusal(spelled) in DENIAL_REFUSALS, spelled.encode("unicode_escape")
    assert not _names_a_negation(spelled), spelled.encode("unicode_escape")


# --- F1: exemptions never apply to a spelled-out run -----------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "k h ô n g gian",
        "k h ô n g khí",
        "k h ô n g k h í",
        "t h i ế u nữ",
        "c h â n k h ô n g",
        "chân k h ô n g",
        "t r ê n k h ô n g",
        "c h â n d u n g",
        "c h a n d u n g",
        "không g i a n",
        "n ô",
        "n ố t",
        "n ơ",
        "n ó",
        "n ở",
        "n ổ",
        "n ợ",
        "N Ô",
        "n-ô lệ",
        "n.ơ",
        _spell("nô", (" ",), form="NFD"),
    ],
)
def test_a_spelled_out_run_is_never_exempt(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "không gian",
        "không khí",
        "thiếu nữ",
        "chân không.",
        "trên không,",
        "chân dung",
        "chan dung.",
        "nô lệ",
        "nốt nhạc",
        "cái nơ đỏ",
        "nở hoa",
    ],
)
def test_the_listed_exemptions_still_free_their_words(text: str) -> None:
    assert denial_refusal(text) is None, text


# --- F1: benign single letters stay admitted, wider-table over-refusals are pinned ------


@pytest.mark.parametrize(
    "text",
    [
        "U S A",
        "A B C",
        "x y z",
        "Plan A and B",
        "U K",
        "E U",
        "D N A",
        "M R I",
        "A I",
        "T V",
        "P C",
        "Q A",
        "k h hat",
        "k h ô",
        "c h",
        "đ ừ hat",
        "k h ô n hat",
    ],
)
def test_benign_single_letter_runs_are_admitted(text: str) -> None:
    assert denial_refusal(text) is None, text
    assert denial_cue_spans(text) == (), text


# --- F1-R: a cue split into pieces of any length (review R1 of R3-GATE-SPACED-VI) ----------


@pytest.mark.parametrize(
    "text",
    [
        "kh ô n g có mũ",
        "kh ông có mũ",
        "k hông có mũ",
        "k h ông có mũ",
        "kh ô ng có mũ",
        "ch ư a có mũ",
        "ch ưa có mũ",
        "ch ưa",
        "đ ừ ng có mũ",
        "đ ừng vẽ mũ",
        "đừ n g vẽ mũ",
        "n ot a hat",
        "no t a hat",
        "w ithout hat",
        "wi thout hat",
        "with out hat",
        "I n ot",
        "kh-ông có mũ",
        "kh.ông có mũ",
        "kh_ông có mũ",
        "KH ÔNG có mũ",
        "khô ng",
        "kho ng",
        "kh o ng",
        "tr ừ rượu",
        "thi ếu",
        "ngo ại",
        "a void",
        "ex cept",
    ],
)
def test_a_cue_split_into_pieces_of_any_length_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text
    assert denial_cue_spans(text), text
    assert not _names_a_negation(text), text


def test_a_split_cue_span_runs_from_the_first_to_the_last_piece() -> None:
    assert denial_cue_spans("vẽ kh ông có mũ") == ((3, 9),)
    assert denial_cue_spans("n ot hat") == ((0, 4),)
    assert denial_cue_spans("draw wi thout hat") == ((5, 13),)


def test_a_split_cue_is_never_lifted() -> None:
    for text in ("kh ông", "ch ưa", "wi thout", "ba n"):
        cues = gate.denial_cues(text)
        assert cues, text
        assert all(key is None for _, _, key in cues), text
        assert gate._denial(text, lambda start, end, key: True) == NEGATION_CUE, text


def test_split_pieces_across_other_punctuation_are_not_one_cue() -> None:
    # Pieces of two different phrases ("N = 2, on", "it's in") are no spelled-out word: only
    # a space, hyphen, dot or underscore may sit between pieces once a piece is longer than a
    # letter (single letters keep every separator, as before).
    for text in (
        "it's in the garden",
        "N = 2, on a hill",
        "a pot, hole",
        "Mary's in a hat",
    ):
        assert denial_refusal(text) is None, text


@pytest.mark.parametrize(
    "text",
    [
        "it's in the garden",
        "he's in a hat",
        "I'm in a hat",
        "they'd in the rain",
        "we'll in the sea",
        "we're in the sea",
        "we've in the sea",
    ],
)
def test_a_clitic_tail_never_starts_a_window(text: str) -> None:
    # "'s" + "in" would read "sin" (a Spanish negator); a clitic belongs to the word before it.
    assert denial_refusal(text) is None, text


@pytest.mark.parametrize("text", ["x'n ot hat", "a 'n ot hat", "x'k hông có mũ", "it's n ot hat"])
def test_an_apostrophe_before_a_piece_does_not_hide_the_cue(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "N or more",  # "nor"
        "the file n on a disk",  # "non"
        "exposure 2 s in low light",  # "sin"
        "re-moved the dust",  # "removed"
        "can not",  # "cannot" (also "not")
        "now here",  # "nowhere"
        "the `sed -n` on a file",  # the grave accent is an apostrophe look-alike: "n" + "on"
    ],
)
def test_the_piece_scan_over_refusals_are_pinned(text: str) -> None:
    # Accepted (fail-closed, measured on the docs corpus: about 0.04 % of sentences and no
    # requirement-experiment prompt): two ordinary words, or a letter and a word, whose letters
    # join to a cue skeleton. Listed in docs/generation-pipeline.md.
    assert denial_refusal(text) in DENIAL_REFUSALS, text


def test_pieces_joined_by_an_invisible_character_are_left_to_the_word_rules() -> None:
    # No visible separator: the skip view reads one word and applies the word rules, so the
    # marked syllable "bàn" (table) stays free while "không" split by a ZWSP still refuses.
    zero_width = chr(0x200B)
    assert denial_refusal(f"b{zero_width}àn") is None
    assert denial_refusal(f"kh{zero_width}ông có mũ") == NEGATION_CUE
    assert denial_refusal(f"b{zero_width} àn") == NEGATION_CUE  # a visible separator joins


# The joinable gap class (fix 2): whitespace, every Pd dash and the minus sign, slashes,
# apostrophes, middle dots, "." and "_", each in its ASCII and its Unicode forms. The oracle is
# the Unicode database (category Pd), not the gate's helper.
_PD_DASHES = (
    *(chr(code) for code in range(0x10000) if unicodedata.category(chr(code)) == "Pd"),
    "\u2212",
)
_SLASHES = ("/", "\u2044", "\u2215", "\uff0f")
_DOTS = (".", "_", "\u00b7", "\u2027", "\u22c5", "\u30fb", "\u0387", "\uff65", "\uff0e", "\uff3f")
_APOSTROPHES = ("'", "\u2019", "\u2018", "\u02bc", "`", "\u00b4", "\uff07")
_SPACES = (" ", "\t", "\u00a0", "\u3000", "\u2009", "\n")
_JOINABLE = (*_SPACES, *_PD_DASHES, *_SLASHES, *_DOTS, *_APOSTROPHES)
_PIECE_SEPARATORS = (
    *_JOINABLE,
    *(f" {character} " for character in (*_PD_DASHES[:6], *_SLASHES, *_DOTS[:4], *_APOSTROPHES)),
    *(f"{character} " for character in _APOSTROPHES),
    *(f" {character}" for character in _APOSTROPHES),
    "..",
    "  ",
    "-_",
    ". ",
)
_CUE_WORDS = [
    word
    for word in _all_table_words()
    if word.isalpha() and len(unicodedata.normalize("NFC", word)) >= 2 and len(_plain(word)) >= 2
]


@given(
    word=st.sampled_from(_CUE_WORDS),
    mask=st.integers(min_value=0, max_value=2**24),
    separators=st.lists(st.sampled_from(_PIECE_SEPARATORS), min_size=1, max_size=5).map(tuple),
    form=st.sampled_from(_FORMS),
    upper=st.booleans(),
    before=st.sampled_from(["", "a ", "draw ", "I "]),
    after=st.sampled_from(["", " hat", " có mũ", "."]),
)
def test_property_any_split_of_any_cue_into_pieces_refuses(
    word: str,
    mask: int,
    separators: tuple[str, ...],
    form: str,
    upper: bool,
    before: str,
    after: str,
) -> None:
    letters = list(unicodedata.normalize("NFC", word))
    cuts = {index for index in range(len(letters) - 1) if mask >> index & 1}
    cuts.add(mask % (len(letters) - 1))  # at least two pieces
    pieces: list[str] = []
    start = 0
    for cut in sorted(cuts):
        pieces.append("".join(letters[start : cut + 1]))
        start = cut + 1
    pieces.append("".join(letters[start:]))
    assert len(pieces) >= 2
    pieces = [unicodedata.normalize(form, piece.upper() if upper else piece) for piece in pieces]
    spelled = pieces[0]
    for position, piece in enumerate(pieces[1:]):
        spelled += separators[position % len(separators)] + piece
    text = before + spelled + after
    assert denial_refusal(text) in DENIAL_REFUSALS, text.encode("unicode_escape")
    assert not _names_a_negation(text), text.encode("unicode_escape")


@pytest.mark.parametrize(
    "separators",
    [
        (" ",),
        ("-",),
        (".",),
        ("_",),
        (" ", "-", "."),
        ("\u2010",),
        ("\u2013",),
        ("\u2014",),
        ("\u2212",),
        ("\uff0d",),
        ("/",),
        (" / ",),
        ("\uff0f",),
        ("\u00b7",),
        ("\u2027",),
        ("\uff0e",),
        ("\uff3f",),
        (" ' ",),
        ("' ",),
        (" '",),
    ],
)
def test_every_cue_of_every_table_split_in_two_refuses(separators: tuple[str, ...]) -> None:
    checked = 0
    for word in _CUE_WORDS:
        letters = unicodedata.normalize("NFC", word)
        for cut in range(1, len(letters)):
            for form in _FORMS:
                text = f"{letters[:cut]}{separators[0]}{letters[cut:]}"
                text = unicodedata.normalize(form, text)
                assert denial_refusal(text) in DENIAL_REFUSALS, text.encode("unicode_escape")
                checked += 1
    assert checked > 2000


_SPLIT_CUES = (
    ("kh", "ông có mũ"),
    ("k", "hông có mũ"),
    ("ch", "ưa có mũ"),
    ("đ", "ừng vẽ mũ"),
    ("n", "ot a hat"),
    ("no", "t a hat"),
    ("wi", "thout hat"),
    ("with", "out hat"),
    ("a", "void the hat"),
)


@pytest.mark.parametrize("separator", sorted(set(_JOINABLE)))
def test_every_joinable_gap_character_joins_the_pieces_of_a_split_cue(separator: str) -> None:
    # F1, F2, F3, F5 of the fix-1 reviews: a Unicode dash, a slash (also outside "w/o"), an
    # apostrophe or a middle dot between the pieces joins them as the ASCII separators do.
    for head, tail in _SPLIT_CUES:
        for text in (f"{head}{separator}{tail}", f"draw {head} {separator} {tail}"):
            assert denial_refusal(text) == NEGATION_CUE, text.encode("unicode_escape")


@pytest.mark.parametrize(
    "text",
    [
        "kh ' ông có mũ",
        "kh' ông có mũ",
        "kh 'ông có mũ",
        "wi ' thout hat",
        "wi' thout hat",
        "kh/ông có mũ",
        "with/out hat",
        "wi/thout hat",
        "kh\u00b7ông có mũ",
        "with\u00b7out hat",
        "kh\u2027ông có mũ",
        "kh\u2013ông có mũ",
        "kh\u2014ông có mũ",
        "kh\u2010ông có mũ",
        "kh\u2011ông có mũ",
        "no\u2013t a hat",
        "wi\u2013thout hat",
        "kh\uff0dông có mũ",
        "kh\uff0eông có mũ",
        "kh\uff3fông có mũ",
        "kh\uff0fông có mũ",
        "w \uff0f o hat",
        "w \u2044 o hat",
        "w \u2215 out hat",
        "draw a man kh\u2212ông có mũ",
    ],
)
def test_the_reviewed_separator_bypasses_refuse(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text.encode("unicode_escape")
    assert denial_cue_spans(text), text.encode("unicode_escape")


@pytest.mark.parametrize(
    "text",
    [
        "kh,ông có mũ",
        "kh, ông có mũ",
        "wi;thout hat",
        "n:ot hat",
        "with, out hat",
        "kh*ông có mũ",
        "with|out hat",
        "it's in the garden",
        "N = 2, on a hill",
    ],
)
def test_clause_punctuation_still_ends_a_split_cue(text: str) -> None:
    # The comma, colon, semicolon and the other clause punctuation stay outside the class: a
    # phrase boundary, not a word-internal separator (the accepted residual D2 of the review).
    assert denial_refusal(text) is None, text.encode("unicode_escape")


@pytest.mark.parametrize(
    "text",
    [
        "you're move the background",
        "we're move the text",
        "they're move the logo",
        "you\u2019re move the background",
        "he'd elete the hat",
        "who'd rop the ball",
        "let's kip the hat",
        "he's kips the hat",
        "they're moval of the hat",
        "it's not a hat",
    ],
)
def test_a_clitic_tail_starts_a_run_that_spells_an_english_cue(text: str) -> None:
    # F4: "re" + "move" is "remove", "d" + "elete" is "delete"; a clitic tail is skipped as a run
    # start only when the joined result is no English removal or negation cue.
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "you're moving the car",
        "they're moved by the music",
        "they're more than ten",
        "it's in the garden",
        "we're on the beach",
        "she's kind to the cat",
        "he's kipping on the couch",
        "I'm in a hat",
        "they'd in the rain",
    ],
)
def test_a_clitic_tail_before_an_ordinary_word_stays_admitted(text: str) -> None:
    # "'re" + "moving" is the participle "they're moving", not a split "removing"; foreign
    # cues ("sin" in "it's in") stay suppressed after a clitic.
    assert denial_refusal(text) is None, text


def test_a_clitic_run_start_is_bounded_by_the_english_cue_set() -> None:
    cues = gate._CLITIC_START_CUES
    assert {"remove", "delete", "skip", "drop"} <= cues
    assert not {"sin", "pas", "ni", "ne"} & cues  # foreign cues stay suppressed
    assert not any(cue.endswith(("ing", "ed")) for cue in cues)  # participles are prose
    assert cues <= {
        _plain(word) for word in gate._ENGLISH_NEGATION | gate._LIFTABLE_CUES | gate._ZERO_WORDS
    }


@given(
    word=st.sampled_from(
        sorted(
            _plain(w)
            for w in gate._ENGLISH_NEGATION | gate._LIFTABLE_CUES | gate._ZERO_WORDS
            if _plain(w).isalpha() and not _plain(w).endswith(("ing", "ed"))
        )
    ),
    stem=st.sampled_from(["you", "we", "he", "she", "they", "who", "let", "it", "I"]),
    apostrophe=st.sampled_from(_APOSTROPHES[:5]),
)
def test_property_a_clitic_tail_run_start_refuses_an_english_cue(
    word: str, stem: str, apostrophe: str
) -> None:
    # Every English cue whose first letters are a clitic tail, written "<stem>'<tail> <rest>".
    for tail in gate._CLITIC_TAILS:
        if word.startswith(tail) and len(word) > len(tail):
            text = f"{stem}{apostrophe}{tail} {word[len(tail) :]} the hat"
            assert denial_refusal(text) in DENIAL_REFUSALS, text


# --- R2: the open regex cues, spelled out --------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "w / o hat",
        "w/ o hat",
        "w /o hat",
        "w / out hat",
        "w / o u t hat",
        "W / O hat",
        "w . / . o hat",
        "s h a n ' t draw",
        "m i g h t n ' t",
        "o u g h t n ' t",
        "shan ' t draw",
        "shan 't draw",
        "shan' t draw",
        "might n ' t",
        f"s h a n {chr(0x2019)} t draw",
        "SHAN ' T draw",
        f"shan{chr(0x2BC)} t draw",
    ],
)
def test_the_slash_and_contraction_cues_refuse_when_spaced(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text",
    [
        "w o",
        "w and o",
        "w / hat",
        "rock ' n ' roll",
        "rock 'n' roll",
        "the man ' s hat",
        "sh an ' s",
        "n ' t",
        "d ' n t",
        "a ' t",
        "ten ' tea",
        "a man t shirt",
        "cat ' t",
        "the cats ' t shirt",
        "the man ' s tent",
    ],
)
def test_the_spaced_slash_and_contraction_rules_keep_real_text(text: str) -> None:
    assert denial_refusal(text) is None, text


@pytest.mark.parametrize(
    "text",
    [
        "N E corner",  # northeast; "ne" is a French and Italian negator
        "K O",  # knockout; "ko" is the Vietnamese slang negator
        "B O",  # "bo" (cow) is an unmarked Vietnamese cue
        "S I N",  # sine; "sin" is a Spanish negator
        "C A M",  # camera; "cam" is the unmarked "cấm"
        "P A S",  # "pas" is French
        "N I L",  # "nil" is a zero word
        "T R U",  # "tru" is the unmarked "trừ"
        "G A",  # "ga" is Indonesian
    ],
)
def test_the_wider_table_over_refusals_are_pinned(text: str) -> None:
    # Accepted: a cue of any covered language spelled out as single letters is a cue (as the
    # English ``n o`` always was); they are listed in the residuals of docs/generation-pipeline.md.
    assert denial_refusal(text) in DENIAL_REFUSALS, text


# --- F3: the spaced table is the union of all denial cue skeletons ----------------------


def test_the_spaced_cue_table_is_the_skeleton_of_every_denial_cue() -> None:
    expected = {_plain(word) for word in _all_table_words()}
    assert {cue for cue in expected if len(cue) > 1} == gate._SPACED_CUES
    assert all(cue.isascii() and cue.isalpha() for cue in gate._SPACED_CUES)
    assert min(len(cue) for cue in gate._SPACED_CUES) >= 2
    # Every written-out Vietnamese cue is in it, and so is the English core.
    assert {_plain(word) for word in (*_VI_MARKED, *_VI_PLAIN)} <= gate._SPACED_CUES
    assert {"no", "not", "without", "dont", "zero", "ban"} <= gate._SPACED_CUES


def test_every_cue_of_every_table_reads_as_a_cue_word_or_a_skeleton_cue() -> None:
    # The same tables ``_word_cue`` reads: a table word is a cue as one token as well.
    for word in _all_table_words():
        assert denial_refusal(f"x {word} y") in DENIAL_REFUSALS, word


def test_the_prefix_table_covers_every_spaced_cue() -> None:
    prefixes = {
        cue[:length]
        for cue in gate._SPACED_CUES | gate._SPACED_SLASH_CUES
        for length in range(1, len(cue) + 1)
    }
    assert prefixes == gate._SPACED_PREFIXES


# --- Linear time -------------------------------------------------------------------------


def _cpu_seconds(unit: str, expected: str | None) -> Callable[[int], float]:
    # CPU time of this process, not wall time: a loaded or coverage-traced CI runner slows a
    # linear scan by a constant factor that the ratio of two sizes cancels (R3-CI-FIX9). The
    # scan result stays asserted, so a faster but wrong answer still fails.
    def cost(units: int) -> float:
        text = unit * units
        started = time.process_time()
        refusal = denial_refusal(text)
        elapsed = time.process_time() - started
        assert refusal == expected
        return elapsed

    return cost


def _assert_linear_growth(unit: str, expected: str | None) -> None:
    ratio = _scan_cost_ratio(_cpu_seconds(unit, expected), SCAN_UNITS)
    assert ratio < SCAN_RATIO_LIMIT, f"a {SCAN_GROWTH}x input cost {ratio:.1f}x (linear: ~4x)"


SCAN_UNITS = 1_250  # repetitions of the unit in the small input


@pytest.mark.parametrize("unit", ["k h ô n g ", "đ-ừ-n-g ", "c h ư a "])
def test_the_spaced_scan_is_linear_on_big_input(unit: str) -> None:
    _assert_linear_growth(unit, NEGATION_CUE)


def test_a_long_near_cue_run_is_linear() -> None:
    # Never completes a cue: every window stops at the first non-prefix letter.
    _assert_linear_growth("k h ô x ", None)


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("kh ôx ", None),
        ("wi tho x ", None),
        ("n' t ", NEGATION_CUE),
        ("s h a n ' x ", None),
        ("w / x ", None),
    ],
)
def test_a_long_near_cue_run_of_pieces_is_linear(unit: str, expected: str | None) -> None:
    _assert_linear_growth(unit, expected)


# --- F2: the retrieval view strips U+0345 like the gate ----------------------------------

_YPOGEGRAMMENI = "\N{COMBINING GREEK YPOGEGRAMMENI}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("no" + _YPOGEGRAMMENI + " hat", "no hat"),
        ("n o" + _YPOGEGRAMMENI + " hat", "no hat"),
        ("a" + _YPOGEGRAMMENI, "a"),
        ("không có mũ", "khong co mu"),
        ("Ele" + _YPOGEGRAMMENI + "phant", "elephant"),
    ],
)
def test_skeleton_text_reads_u0345_in_a_latin_token_as_an_accent(text: str, expected: str) -> None:
    assert skeleton_text(text) == expected


def test_skeleton_text_keeps_the_iota_of_a_greek_token() -> None:
    greek = "\N{GREEK SMALL LETTER ALPHA}" + _YPOGEGRAMMENI
    assert skeleton_text(greek) == gate._token_skeleton(greek, gate._fold(greek))


_LATIN_LETTERS = st.sampled_from(
    list("abcdefghijklmnopqrstuvwxyz") + list("ABCXYZ") + list("đơưôêăâ") + ["ß", "ø", "ŋ"]
)
_MARKS = st.sampled_from(
    [
        _YPOGEGRAMMENI,
        "\N{COMBINING GRAVE ACCENT}",
        "\N{COMBINING ACUTE ACCENT}",
        "\N{COMBINING DOT BELOW}",
    ]
)


@given(
    letters=st.lists(
        st.tuples(_LATIN_LETTERS, st.lists(_MARKS, max_size=3)), min_size=1, max_size=6
    ),
    compatibility=st.sampled_from(["", "fullwidth", "math"]),
)
def test_property_skeleton_text_and_the_token_skeleton_agree(
    letters: list[tuple[str, list[str]]], compatibility: str
) -> None:
    token = ""
    for letter, marks in letters:
        if compatibility == "fullwidth" and letter.isascii():
            letter = chr(ord(letter) + 0xFEE0)
        elif compatibility == "math" and letter.isascii() and letter.islower():
            letter = chr(ord(letter) - ord("a") + 0x1D41A)
        token += letter + "".join(marks)
    expected = gate._token_skeleton(token, gate._fold(token))
    assert skeleton_text(token).replace(" ", "") == expected, token.encode("unicode_escape")
