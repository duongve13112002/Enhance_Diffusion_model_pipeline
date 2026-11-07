"""Vietnamese compound phrase allowlist and the U+0345 fold hole (R3-GATE-COMPOUNDS).

Invariants under test (``generation_keyword_gate``), both fail-closed:

1. A cue-bearing token loses its cue only as the cue word of one occurrence of a listed
   phrase (``_COMPOUND_ENTRIES``, decision 385): the words are consecutive tokens whose exact
   spellings (raw token after NFC and case folding, never skeleton or NFKC matching, no
   default-ignorable character inside) equal the entry, separated by ASCII spaces only on the
   raw offsets; a tail-position entry (the cue is its last word: ``chân không``) counts only
   when it is clause-final (end of text or followed at once by ``, . ; ! ? ) ] }``). The
   decision is local to the occurrence and made in every token view; a missing, empty or
   invalid table exempts nothing and a failing matcher raises.
   A slice of a longer text (a ledger segment) is judged against the whole text: the end of
   the slice is no clause end, so ``denial_cues(slice, following)`` reads the character after
   the slice and a newline or ``。`` is no closer.
2. U+0345 (COMBINING GREEK YPOGEGRAMMENI) folds to the letter iota under casefold; fused to
   a Latin letter it must not change the skeleton of the word (``noͅ`` stays ``no``), while
   a token without a Latin letter keeps its skeleton. "Latin" is judged on the compatibility
   decomposition, so a math, circled or fullwidth letter beside the mark counts as Latin.

The oracle (entry table, reference matcher) is written out below and not taken from the
implementation. Vietnamese text is NFC in the source; NFD forms are derived at run time
(Windows/Linux parity). The corpus is synthetic.
"""

from __future__ import annotations

import re
import string
import time
import unicodedata
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_keyword_gate as gate
from image_correction.generation_keyword_gate import (
    _ENGLISH_NEGATION,
    _LIFTABLE_CUES,
    _ZERO_WORDS,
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
from tests.support.generation_polarity import JudgeDouble
from tests.unit.test_generation_keyword_gate_nofamily import (
    SCAN_GROWTH,
    SCAN_RATIO_LIMIT,
    _scan_cost_ratio,
)
from tests.unit.test_generation_polarity_admission import _judge, _runtime
from tests.unit.test_generation_retrieval_attacks import Item, _prose, _reasons, _set

LATIN = KeywordGate(max_characters=128, scripts=frozenset({"latin"}))
ZWSP = "\N{ZERO WIDTH SPACE}"
SHY = "\N{SOFT HYPHEN}"
ZWJ = "\N{ZERO WIDTH JOINER}"
NBSP = "\N{NO-BREAK SPACE}"
YPOGEGRAMMENI = "\N{COMBINING GREEK YPOGEGRAMMENI}"

# The decision-385 entry table, spelled out (NFC literals; a test asserts the NFC form and
# NFD forms are derived at run time): (words, index of the cue word).
_KHONG = "không"
_KHI = "khí"
_THIEU = "thiếu"
_NU = "nữ"
_CHAN = "chân"
_TREN = "trên"
_ENTRIES = (
    ((_KHONG, "gian"), 0),
    ((_KHONG, _KHI), 0),
    ((_THIEU, _NU), 0),
    ((_CHAN, _KHONG), 1),
    ((_TREN, _KHONG), 1),
    ((_CHAN, "dung"), 1),
    (("chan", "dung"), 1),
)
_CLOSERS = ",.;!?)]}"
# The entries that count only at a clause end (decision 385); the marked ``chân dung`` has no
# follow-up condition (decision 389), like the head-initial entries.
_FINAL = frozenset({(_CHAN, _KHONG), (_TREN, _KHONG), ("chan", "dung")})


def _nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


def _admitted(text: str) -> bool:
    return denial_refusal(text) is None


def _requested(keyword_set: GenerationKeywordSet) -> list[str]:
    return [item.query for item in keyword_set.keywords if item.status == "request"]


# --- 1: the table ------------------------------------------------------------------------


def test_the_entry_table_is_exactly_the_reviewed_list() -> None:
    table = gate._COMPOUND_ENTRIES
    assert [(entry.words, entry.cue) for entry in table] == list(_ENTRIES)
    assert {entry.words for entry in table if entry.clause_final} == _FINAL
    assert all(entry.reason.strip() for entry in table)


def test_every_entry_is_canonical_and_its_cue_word_is_a_real_cue() -> None:
    for entry in gate._COMPOUND_ENTRIES:
        assert len(entry.words) == 2
        for word in entry.words:
            assert word == unicodedata.normalize("NFC", word)
            assert word == word.casefold()
            assert word.isalpha() and " " not in word
            assert not any(gate._is_cjk(character) for character in word)
        assert 0 <= entry.cue < len(entry.words)
        cue_word = entry.words[entry.cue]
        # The exempt word is a cue of the gate without the table, never a zero word.
        token = gate._tokens(cue_word)[0]
        assert gate._word_cue(token) is not None, cue_word
        assert token.skeleton not in _ZERO_WORDS
        # The table is no way around the English cues: no entry holds one of their skeletons.
        for word in entry.words:
            assert gate._tokens(word)[0].skeleton not in _ENGLISH_NEGATION | _ZERO_WORDS


def test_no_entry_is_a_marked_form_of_an_unmarked_cue_without_its_own_entry() -> None:
    # PM answer 1: ``khong gian`` / ``khong khi`` are NOT entries; unmarked ``khong`` stays a cue.
    for text in ("khong gian", "khong khi", "thieu nu", "chan khong", "tren khong"):
        assert not _admitted(text), text


@pytest.mark.parametrize(
    "table",
    [(), None, "không gian", [("không", "gian")], (("không",),), 42],
    ids=["empty", "none", "str", "bad-shape", "short", "int"],
)
def test_a_missing_empty_or_malformed_table_exempts_nothing(
    monkeypatch: pytest.MonkeyPatch, table: object
) -> None:
    monkeypatch.setattr(gate, "_COMPOUND_ENTRIES", table)
    for text in ("không gian", "không khí", "thiếu nữ", "chân không", "chan dung"):
        assert denial_refusal(text) == NEGATION_CUE, text


def test_an_entry_that_is_not_canonical_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = gate._COMPOUND_ENTRIES[0]
    bad = (
        type(entry)(("Không", "gian"), 0, False, "upper case"),
        type(entry)((_nfd(_KHONG), "gian"), 0, False, "NFD"),
        type(entry)((_KHONG, "gian"), 5, False, "cue index out of range"),
        type(entry)((_KHONG, "gi an"), 0, False, "space inside a word"),
        type(entry)((_KHONG, ""), 0, False, "empty word"),
        type(entry)((_KHONG, "gian"), 0, 1, "flag is no bool"),
        type(entry)((_KHONG, "gian"), 0, None, "flag is missing"),
    )
    monkeypatch.setattr(gate, "_COMPOUND_ENTRIES", bad)
    assert denial_refusal("không gian") == NEGATION_CUE
    assert denial_refusal("Không gian") == NEGATION_CUE


def test_a_failing_matcher_never_opens_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(gate, "_compound_exemptions", broken)
    with pytest.raises(RuntimeError):
        denial_refusal("không gian")
    with pytest.raises(RuntimeError):
        denial_cue_spans("không gian")
    # G5: ``keyword_refusal`` and ``generation_subject_refusal`` read no cue any more, so they
    # never reach the matcher; only the cue-table entry points above are left to exercise
    # (they go in step 2 with the tables).


# --- 2: admitted phrases ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "không gian",
        "không khí",
        "thiếu nữ",
        "Không Gian",
        "KHÔNG GIAN",
        "Không Khí",
        "THIẾU NỮ",
        "một không gian đẹp",
        "bầu không khí",
        "thiếu nữ mặc áo dài",
        "không gian và không khí",
        "không  gian",  # only U+0020 between the words, a run of them included
        "không gian, không khí.",
        "chân không",
        "trên không",
        "chân dung",
        "chan dung",
        "Chân dung",
        "Chan dung",
        "CHÂN DUNG",
        "chân dung cô gái",  # decision 389: marked, no follow-up condition
        "Chân Dung cô gái",
        "vẽ chân dung cô gái đội nón",
        "chân dung ",
        "chân  dung cô gái",
        "chân dung và chân dung",
        "bay trên không",
        "bơm chân không",
        "bay trên không.",
        "vẽ chân dung, đẹp",
        "(chân không)",
        "[chân dung]",
        "{trên không}",
        "chan dung!",
        "chân dung?",
        "chân dung;",
        "chân  dung",
        "chân không, có giày",  # decided: a comma closes the clause
        "chân không gian",  # ``không gian`` matches; ``chân`` is no cue
        "trên không gian",
        "không khí hậu",  # recorded residual: the phrase plus ``hậu`` reads as the phrase
        "thiếu nữ trang",  # recorded residual: lacking jewellery vs women's jewellery
        "không gian bếp",  # recorded residual: no kitchen bay vs kitchen space
    ],
)
def test_a_listed_phrase_is_no_cue(text: str) -> None:
    assert _admitted(text), text
    assert denial_cue_spans(text) == (), text
    assert _admitted(_nfd(text)), text


@pytest.mark.parametrize("entry", _ENTRIES, ids=lambda entry: " ".join(entry[0]))
def test_every_entry_is_admitted_in_every_spelling_form(
    entry: tuple[tuple[str, str], int],
) -> None:
    phrase = " ".join(entry[0])
    for spelling in (phrase, _nfd(phrase), phrase.upper(), _nfd(phrase.upper()), phrase.title()):
        assert _admitted(spelling), spelling
        assert _admitted(f"vẽ {spelling}"), spelling
        assert _admitted(f"{spelling}."), spelling


def test_the_keyword_and_roster_paths_admit_a_phrase() -> None:
    for text in ("không gian", "không khí", "thiếu nữ", "chân không", "trên không", "Chan dung"):
        query = normalize_ingress_text(text, field="keyword")
        assert keyword_refusal((text,), query, LATIN) is None, text
        assert generation_subject_refusal(text) is None, text


# --- 3: real negation always refuses -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "không có nón",
        "không đội nón",
        "không có gian",
        "không",
        "không có",
        "không giann",
        "không giang",
        "không gianx",
        "không khíx",
        "thiếu nữa",
        "thiếu",
        "thiếu nữ" + "x",
        "trống không",  # recorded over-refusal
        "không không gian",
        "không gian không có cây",
        "không khí không",
        "đừng không gian",
        "chẳng không khí",
        "chưa không gian",
        "không gian đừng",
        "đừng thiếu nữ",
        "không thiếu nữ",
    ],
)
def test_real_negation_still_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text
    assert denial_refusal(_nfd(text)) == NEGATION_CUE, text


def test_the_negator_beside_a_phrase_keeps_exactly_its_own_span() -> None:
    assert denial_cue_spans("không không gian") == ((0, 5),)
    assert denial_cue_spans("không gian không có cây") == ((11, 16),)
    assert denial_cue_spans("không khí không") == ((10, 15),)
    assert denial_cue_spans("đừng không gian") == ((0, 4),)
    assert denial_cue_spans("chẳng không khí") == ((0, 5),)
    assert denial_cue_spans("chưa không gian") == ((0, 4),)
    # two occurrences of the cue word, one phrase: only the phrase one is exempt
    assert denial_cue_spans("không gian, không có gian") == ((12, 17),)
    assert denial_cue_spans("không gian không khí không") == ((21, 26),)


@pytest.mark.parametrize(
    "text",
    [
        "không gian without",
        "no không gian",
        "không khí sans",
        "không gian rather than",
        "except không gian",
        "không gian nicht",
        "kein không khí",
        "không gian never",
        "thiếu nữ without hat",
        "no thiếu nữ",
        "chân không but not red",
        "bay trên không, no hat",
    ],
)
def test_a_foreign_or_english_cue_beside_a_phrase_still_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text


@pytest.mark.parametrize(
    "text", ["không gian 0", "zero không khí", "không khí none", "0 thiếu nữ", "chân không zero"]
)
def test_a_zero_beside_a_phrase_still_refuses(text: str) -> None:
    assert denial_refusal(text) in {ZERO_QUANTITY, NEGATION_CUE}, text


def test_unmarked_negators_in_a_marked_prompt_still_refuse() -> None:
    # PM answer 3: phrase entries only; no context rule lifts an unmarked word.
    for text in (
        "dung vẽ nón",
        "khong có nón",
        "chua vẽ nón",
        "chang có nón",
        "ko có nón",
        "xoa nón",
        "bo nón",
        "vẽ cô gái dung nón",
    ):
        assert not _admitted(text), text


# --- 4: tail position needs a clause end ------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "chân không có giày",
        "trên không có mây",
        "bé chân không đội nón",
        "chân không đi giày",
        "chân không không",
        "chân không ",
        "chân không :",
        "chân không:",
        "chân không-",
        "chân không\n",
        'chân không"',
        "chân không…",
        "chan dung cô gái",
        "chan dung co gai",  # unmarked: keeps the clause-final rule (decision 389)
        "chan dung ",
        "chan dung và nón",
        "chân không' có giày",
        "chân không'",
    ],
)
def test_a_tail_entry_that_is_not_clause_final_refuses(text: str) -> None:
    assert denial_refusal(text) == NEGATION_CUE, text
    assert denial_refusal(_nfd(text)) == NEGATION_CUE, text


@pytest.mark.parametrize("closer", list(_CLOSERS))
def test_every_clause_closer_ends_a_tail_entry(closer: str) -> None:
    for entry in ("chân không", "trên không", "chân dung", "chan dung"):
        assert _admitted(entry + closer), (entry, closer)
        assert _admitted(entry + closer + " có nón"), (entry, closer)


@pytest.mark.parametrize(
    "text", ["chân đừng vẽ", "chân dung không có mũ", "chan dung co gai", "chân dung đừng vẽ mũ"]
)
def test_the_marked_portrait_needs_no_clause_end_but_keeps_every_other_cue(text: str) -> None:
    # Decision 389: marked ``dung`` is the content word (the negator is ``đừng``), so the
    # exact marked spelling is admitted with a follow-up; exact spelling, never a skeleton,
    # keeps ``chân đừng`` refused, and the unmarked ``chan dung`` keeps the clause-final rule.
    assert denial_refusal(text) == NEGATION_CUE, text
    assert denial_refusal(_nfd(text)) == NEGATION_CUE, text


def test_the_marked_portrait_exempts_only_its_own_dung() -> None:
    assert denial_cue_spans("chân dung cô gái") == ()
    assert denial_cue_spans("chân dung không có mũ") == ((10, 15),)
    assert denial_cue_spans("chân dung dung vẽ") == ((10, 14),)
    assert denial_cue_spans("chan dung co gai") == ((5, 9),)
    assert generation_subject_refusal("chân dung cô gái") is None
    assert generation_subject_refusal("chan dung co gai") is None  # no cue is read (G5)
    query = normalize_ingress_text("chân dung cô gái", field="keyword")
    assert keyword_refusal(("chân dung cô gái",), query, LATIN) is None


def test_the_tail_cue_span_of_a_refused_occurrence_is_the_tail_word() -> None:
    assert denial_cue_spans("chân không có giày") == ((5, 10),)
    assert denial_cue_spans("bé chan dung cô gái") == ((8, 12),)
    assert denial_cue_spans("bé chân dung cô gái") == ()  # marked: no follow-up condition


# --- 5: exact spelling, position-bound, never a skeleton --------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "chân đừng",
        "chan đừng",
        "đừng chân dung",
        "dung chan dung",
        "chan dung đừng",
        "trên đừng",
        "thiếu nứ",
        "không g\N{CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I}an",
        "không g\N{LATIN SMALL LETTER DOTLESS I}an",
        "kh\N{GREEK SMALL LETTER OMICRON}ng gian",  # for ô
    ],
)
def test_a_look_alike_or_wrong_position_word_is_no_phrase(text: str) -> None:
    assert not _admitted(text), text


def test_no_skeleton_spelling_confers_the_exemption() -> None:
    # Differential oracle: a variant of an entry word that is not the entry's exact
    # spelling reads exactly as it would without the table.
    def verdict(text: str) -> tuple[str | None, tuple[tuple[int, int], ...]]:
        return denial_refusal(text), denial_cue_spans(text)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(gate, "_COMPOUND_ENTRIES", ())
        baseline = {}
        variants: list[str] = []
        for entry, _ in _ENTRIES:
            for index, word in enumerate(entry):
                for letter_index, letter in enumerate(word):
                    for replacement in _letters_like(letter):
                        for mark in ("", "\N{COMBINING ACUTE ACCENT}", "\N{COMBINING DOT BELOW}"):
                            mutated = (
                                word[:letter_index] + replacement + mark + word[letter_index + 1 :]
                            )
                            words = list(entry)
                            words[index] = mutated
                            variants.append(" ".join(words))
        for text in variants:
            baseline[text] = verdict(text)
    for text in variants:
        exact = any(
            unicodedata.normalize("NFC", text).casefold() == " ".join(e) for e, _ in _ENTRIES
        )
        if not exact:
            assert verdict(text) == baseline[text], (
                text.encode("unicode_escape"),
                unicodedata.unidata_version,
            )


def _letters_like(letter: str) -> list[str]:
    found = [letter]
    for code in range(0x20, 0x2000):
        character = chr(code)
        if (
            character.isalpha()
            and character != letter
            and gate._skeleton(gate._fold(character)) == gate._skeleton(letter)
        ):
            found.append(character)
    return found


# --- 6: separators and invisible characters ------------------------------------------------------


@pytest.mark.parametrize(
    "separator",
    [
        ",",
        ", ",
        ". ",
        "-",
        "/",
        "\n",
        "\t",
        "\r\n",
        NBSP,
        "\N{IDEOGRAPHIC SPACE}",
        "\N{EN SPACE}",
        "_",
        ":",
        "'",
        "\N{RIGHT SINGLE QUOTATION MARK}",
        "|",
        "0",
        ZWSP,
        SHY,
        ZWJ,
        "\N{ZERO WIDTH NON-JOINER}",
        "\N{WORD JOINER}",
        " " + ZWSP,
        ZWSP + " ",
        " , ",
        "  -  ",
    ],
)
def test_only_ascii_spaces_join_the_words_of_a_phrase(separator: str) -> None:
    for first, second in (
        (_KHONG, "gian"),
        (_KHONG, _KHI),
        (_THIEU, _NU),
        (_CHAN, _KHONG),
        (_TREN, _KHONG),
        (_CHAN, "dung"),
        ("chan", "dung"),
    ):
        assert not _admitted(first + separator + second + "."), (first, separator, second)


def test_invisible_characters_inside_a_phrase_word_refuse() -> None:
    for text in (
        "kh" + ZWSP + "ông gian",
        "không gi" + ZWJ + "an",
        "khô" + SHY + "ng khí",
        "thiế" + ZWSP + "u nữ",
        "ch" + ZWSP + "ân không",
        "chan du" + ZWSP + "ng",
    ):
        assert not _admitted(text), text.encode("unicode_escape")


def test_an_invisible_character_outside_the_phrase_words_changes_nothing() -> None:
    for text in (ZWSP + "không gian", "không gian" + ZWSP, "vẽ " + ZWSP + "thiếu nữ"):
        assert _admitted(text), text.encode("unicode_escape")


def test_apostrophes_next_to_a_phrase_read_in_every_view() -> None:
    # The split view and the apostrophe-joined view must both exempt, else the cue survives.
    assert not _admitted("không' gian")
    assert not _admitted("không gian's")
    assert not _admitted("không 'gian")
    assert not _admitted("không gian" + "\N{RIGHT SINGLE QUOTATION MARK}s")
    assert _admitted("'không gian")
    assert _admitted("không gian'")


def test_glued_and_fullwidth_spellings_are_not_a_phrase() -> None:
    assert _admitted("khônggian")  # one unknown token, whole-word design (unchanged)
    fullwidth = "\N{FULLWIDTH LATIN SMALL LETTER K}hông gian"
    assert not _admitted(fullwidth)  # raw NFC spelling only, never NFKC (decision 385)
    assert not _admitted("kh\N{FULLWIDTH LATIN SMALL LETTER O}̂ng gian")


def test_a_neighbour_that_is_not_the_exact_word_is_no_phrase() -> None:
    for text in ("không giá", "không gia", "không gi", "thiếu nư", "không khi", "không khî"):
        assert not _admitted(text), text


# --- 7: callers: roster, query, ledger --------------------------------------------------------


def test_the_roster_path_reads_no_negation_word_in_any_spelling() -> None:
    # G5: it used to refuse the second group by cue; the model's polarity owns that now.
    for text in ("không gian", "thiếu nữ", "Chân dung", "bay trên không"):
        assert generation_subject_refusal(text) is None, text
    for text in ("không", "không gian không", "chân không có", "khong gian", "không-gian"):
        assert generation_subject_refusal(text) not in (NEGATION_CUE, ZERO_QUANTITY), text


def test_a_cue_in_a_raw_span_is_not_read_whatever_the_merged_query_holds() -> None:
    query = normalize_ingress_text("không gian", field="keyword")
    for raw in (("không gian",), ("không", "gian"), ("gian", "không")):
        assert keyword_refusal(raw, query, LATIN) is None, raw


def test_a_trusted_planner_ledger_requests_a_phrase_and_refuses_the_negated_text() -> None:
    items: list[Item] = [("event", "Vẽ không gian đẹp", None), ("entity", "không gian", [])]
    original, ledger = _prose("Vẽ không gian đẹp.", items)
    assert _requested(_set(original, ledger)) == ["không gian"]
    decomposed: list[Item] = [(kind, _nfd(text), deps) for kind, text, deps in items]
    original, ledger = _prose(_nfd("Vẽ không gian đẹp."), decomposed)
    assert [unicodedata.normalize("NFC", q) for q in _requested(_set(original, ledger))] == [
        "không gian"
    ]
    # The model states the removal (NEGATIVE) beside "Gian": only the removal item is withheld
    # (G5e, per item), the entity of the same clause stays requested.
    separate: list[Item] = [("entity", "Gian", []), ("negative", "không", [])]
    original, ledger = _prose("Gian, không.", separate)
    assert _requested(_set(original, ledger)) == ["gian"]


def test_the_model_states_the_negator_and_the_phrase_stays_requested() -> None:
    # G5: the segment slice and its cue account are deleted. The removal is a second sentence
    # the model types NEGATIVE; the phrase of the first stays requested and the thing removed not.
    negated: list[Item] = [
        ("entity", "Không gian", []),
        ("negative", "Không có mây", [2]),
        ("entity", "mây", []),
    ]
    original, ledger = _prose("Không gian. Không có mây.", negated)
    keyword_set = _set(original, ledger)
    assert "mây" not in _requested(keyword_set)
    assert _requested(keyword_set) == ["không gian"]
    # One entity that holds the negator: no word is read at extraction, so it is requested and
    # the second reader (not a table) is the one that can exclude it.
    bare: list[Item] = [("entity", "Không gian không có mây", [])]
    original, ledger = _prose("Không gian không có mây.", bare)
    keyword_set = _set(original, ledger)
    assert _requested(keyword_set) == ["không gian không có mây"]
    gone, _ = _judge(
        _runtime(JudgeDouble(lambda text: "negated")), "Không gian không có mây.", keyword_set
    )
    assert gone.requested == ()
    assert ("original", "negated_by_judge") in _reasons(gone)


# --- 7b: a slice is judged against the whole text ---------------------------------------------

# One text per way the four views differ: plain, an apostrophe inside another word (the joined
# views), an invisible character inside another word (the skip views), both.
_VIEW_TEXTS = (
    "bé chân không",
    "d'ao bé chân không",
    "a" + ZWSP + "b bé chân không",
    "d'a" + ZWSP + "o bé trên không",
)
_NOT_CLOSERS = ("\n", "\r", "\N{IDEOGRAPHIC FULL STOP}", " ", "x", ":", ZWSP, "…", '"', "-", "'")


@pytest.mark.parametrize("text", _VIEW_TEXTS)
def test_a_slice_end_is_no_clause_end_in_every_view(text: str) -> None:
    views = gate._views(text)
    assert len(views) == 4
    for tokens in views:
        assert gate._compound_exemptions(text, tokens, "") != frozenset(), text
        for closer in _CLOSERS:
            assert gate._compound_exemptions(text, tokens, closer) != frozenset(), closer
            assert gate._compound_exemptions(text, tokens, closer + "x") != frozenset(), closer
        for other in _NOT_CLOSERS:
            assert gate._compound_exemptions(text, tokens, other) == frozenset(), other
            assert gate._compound_exemptions(text, tokens, other + ",") == frozenset(), other


@pytest.mark.parametrize("text", _VIEW_TEXTS)
def test_the_public_cues_of_a_slice_follow_the_whole_text(text: str) -> None:
    assert gate.denial_cues(text) == ()
    assert gate.denial_cues(text, ",") == ()
    for other in _NOT_CLOSERS:
        cues = gate.denial_cues(text, other)
        assert [(start, end) for start, end, _ in cues] == [(len(text) - 5, len(text))], other


def test_a_slice_end_changes_nothing_for_a_phrase_that_needs_no_clause_end() -> None:
    for text in ("không gian", "không khí", "thiếu nữ", "chân dung", "bé chân dung"):
        for following in ("", "\n", "。", "x", " ", ","):
            assert gate.denial_cues(text, following) == (), (text, following)
    for text in ("chân không có", "chân dung không", "không gian không", "chan dung co"):
        for following in ("", ",", "\n"):
            assert gate.denial_cues(text, following) == gate.denial_cues(text), (text, following)


# Retired by G5, named: ``test_a_ledger_segment_slice_is_judged_against_the_whole_text`` pinned
# ``generation_keywords._segment_cues``, the per-segment cue scan of the cue-waiver machinery,
# which is deleted (the keyword path reads no cue; a segment's polarity is the planner's record).
# The whole-text cue-span half stays below until step 2 deletes ``denial_cue_spans``.
def test_the_whole_text_cue_span_of_a_split_clause_is_unchanged() -> None:
    whole = "bé chân không\ncó giày"
    assert denial_cue_spans(whole) == ((8, 13),)


# --- 8: size and time -------------------------------------------------------------------------


# (name, text of size n, expected refusal, n of the small input). The ratio of the CPU time of
# a 4x input to the small one is the same on a fast or a slow, coverage-traced runner; an absolute
# wall bound of 120 s measured the runner, and an Ubuntu run with ``--cov`` exceeded it
# (R3-CI-FIX11). Quadratic growth costs 16x against the 8x limit.
_PHRASE_SCANS = [
    ("repeated-cue", lambda n: "không " * n, NEGATION_CUE, 1_250),
    ("compound-only", lambda n: "không gian " * n, None, 625),
    ("compound-then-cue", lambda n: "không gian " * n + "không", NEGATION_CUE, 625),
    ("long-gap", lambda n: "không" + " " * (10 * n) + "gian", None, 625),
]


@pytest.mark.parametrize(
    ("build", "expected", "small"),
    [case[1:] for case in _PHRASE_SCANS],
    ids=[case[0] for case in _PHRASE_SCANS],
)
def test_the_phrase_scan_is_linear_on_big_input(
    build: Callable[[int], str], expected: str | None, small: int
) -> None:
    def cost(units: int) -> float:
        text = build(units)
        started = time.process_time()
        refusal = denial_refusal(text)
        elapsed = time.process_time() - started
        assert refusal == expected
        return elapsed

    ratio = _scan_cost_ratio(cost, small)
    assert ratio < SCAN_RATIO_LIMIT, f"a {SCAN_GROWTH}x input cost {ratio:.1f}x (linear: ~4x)"


def test_the_boundaries_never_raise() -> None:
    for text in ("", " ", "gian", "không", "chân", "x", "khí", "nữ", "chân khôn"):
        denial_refusal(text)
        denial_cue_spans(text)


# --- 9: oracle properties -----------------------------------------------------------------------

_CUE_WORDS = ("không", "đừng", "chẳng", "chưa", "thiếu", "no", "not", "without", "dung")
_PLAIN_WORDS = (
    "gian",
    "khí",
    "nữ",
    "chân",
    "trên",
    "chan",
    "cô",
    "gái",
    "nón",
    "hat",
    "red",
    "cây",
    "bay",
    "giày",
)
_ZERO_TOKENS = ("zero", "0")
_SEPARATORS = (
    " ",
    "  ",
    ", ",
    ",",
    ". ",
    ".",
    ";",
    "!",
    "?",
    ")",
    "(",
    " - ",
    "-",
    "/",
    "\n",
    "\r\n",
    "\t",
    NBSP,
    ":",
)
_TOKEN = re.compile(r"[^\W\d_]+|\d+")


def _reference(text: str) -> set[tuple[int, int]]:
    """Independent reference matcher: spans of the cues that no table occurrence exempts."""

    tokens = [(m.group().casefold(), m.start(), m.end()) for m in _TOKEN.finditer(text)]
    exempt: set[int] = set()
    index = 0
    while index < len(tokens):
        matched = False
        if index + 1 < len(tokens):
            (left, _, left_end), (right, right_start, right_end) = tokens[index], tokens[index + 1]
            gap = text[left_end:right_start]
            if gap and set(gap) == {" "}:
                for words, cue in _ENTRIES:
                    if (left, right) != words:
                        continue
                    final = right_end == len(text) or text[right_end] in _CLOSERS
                    if words not in _FINAL or final:
                        exempt.add(index + cue)
                        matched = True
                        break
        index += 2 if matched else 1
    spans: set[tuple[int, int]] = set()
    for position, (word, start, end) in enumerate(tokens):
        zero = word in _ZERO_TOKENS
        if (zero or word in _CUE_WORDS) and position not in exempt:
            spans.add((start, end))
    return spans


def _texts(alphabet: tuple[str, ...]) -> st.SearchStrategy[str]:
    # Half of the pieces are a table phrase with a drawn gap, so the draws reach occurrences.
    phrase = st.tuples(
        st.sampled_from([words for words, _ in _ENTRIES]),
        st.sampled_from((" ", " ", " ", "  ", ", ", "-", NBSP)),
    ).map(lambda drawn: drawn[1].join(drawn[0]))
    word = st.sampled_from(alphabet)
    piece = st.tuples(st.one_of(word, phrase), st.sampled_from(_SEPARATORS))
    return st.lists(piece, min_size=0, max_size=7).map(
        lambda pieces: "".join(item + sep for item, sep in pieces)
    )


_ALL_WORDS = _CUE_WORDS + _PLAIN_WORDS + _ZERO_TOKENS


@given(_texts(_ALL_WORDS))
def test_the_gate_agrees_with_the_reference_matcher_property(text: str) -> None:
    # C-P1: refuse iff the reference finds a cue no occurrence exempts; spans equal.
    expected = _reference(text)
    assert set(denial_cue_spans(text)) == expected, text.encode("unicode_escape")
    assert (denial_refusal(text) is not None) == bool(expected)


@given(_texts(_ALL_WORDS), _texts(_ALL_WORDS))
def test_a_neighbouring_text_never_removes_a_cue_property(text: str, extra: str) -> None:
    # C-P2: with a clause break between them, neither side changes the other's cues.
    spans = set(denial_cue_spans(text))
    before = extra + ". "
    after = text + ". " + extra
    assert {(a + len(before), b + len(before)) for a, b in spans} <= set(
        denial_cue_spans(before + text)
    )
    assert spans <= set(denial_cue_spans(after))


@given(st.sampled_from(_ENTRIES), st.characters(), st.booleans())
def test_a_non_space_separator_makes_the_cue_return_property(
    entry: tuple[tuple[str, str], int], separator: str, closed: bool
) -> None:
    # C-P3: any one character other than U+0020 between the words ends the phrase. A
    # character that shows as a letter or a mark glues the words into one unknown token
    # (``khônggian``, whole-word design, unchanged), so it is left out.
    shown = unicodedata.normalize("NFKC", separator)
    if separator == " " or any(unicodedata.category(c)[0] in {"L", "M"} for c in shown):
        return
    words, _ = entry
    text = words[0] + separator + words[1] + ("." if closed else "")
    assert denial_refusal(text) is not None, text.encode("unicode_escape")


@given(st.sampled_from(_ENTRIES), st.sampled_from(_CUE_WORDS))
def test_replacing_the_cue_word_by_another_cue_refuses_property(
    entry: tuple[tuple[str, str], int], other: str
) -> None:
    # C-P4: the entry exempts its own cue word only.
    words, cue = entry
    if other == words[cue]:
        return
    swapped = list(words)
    swapped[cue] = other
    if (tuple(swapped), cue) in _ENTRIES:
        return  # ``chân không`` -> ``chân dung`` is another entry, exempt by its own right
    text = " ".join(swapped)
    assert denial_refusal(text) is not None, text


@given(_texts(_ALL_WORDS))
def test_case_and_normalization_never_change_the_verdict_property(text: str) -> None:
    # C-P5.
    expected = denial_refusal(text)
    assert denial_refusal(_nfd(text)) == expected
    assert denial_refusal(text.upper()) == expected
    assert denial_refusal(_nfd(text.upper())) == expected


@given(
    _texts(
        tuple(word for word in _ALL_WORDS if word not in _CUE_WORDS and word not in _ZERO_TOKENS)
    ),
    st.sampled_from(("đừng", "chẳng", "chưa", "no", "not", "without", "zero", "nicht")),
    st.integers(min_value=0, max_value=1000),
)
def test_adding_a_negator_to_an_admitted_text_refuses_property(
    text: str, negator: str, where: int
) -> None:
    # C-P6: ``không``/``thiếu`` are left out on purpose, as they can form a phrase themselves.
    starts = [match.start() for match in _TOKEN.finditer(text)] or [0]
    position = starts[where % len(starts)]
    inserted = text[:position] + negator + " " + text[position:]
    assert denial_refusal(inserted) is not None, inserted


@given(_texts(_ALL_WORDS), st.integers(min_value=0, max_value=1000))
def test_a_slice_never_exempts_what_the_whole_text_refuses_property(text: str, where: int) -> None:
    # C-P9: cut at a token boundary, the slice read with the character after it keeps every
    # cue of the whole text that lies inside it (the slice only has less context to exempt).
    cuts = [
        position
        for position in range(1, len(text))
        if not text[position - 1].isalnum() or not text[position].isalnum()
    ]
    if not cuts:
        return
    cut = cuts[where % len(cuts)]
    whole = set(denial_cue_spans(text))
    head = {(a, b) for a, b, _ in gate.denial_cues(text[:cut], text[cut : cut + 1])}
    assert {span for span in whole if span[1] <= cut} <= head, (text.encode("unicode_escape"), cut)
    tail = {(a + cut, b + cut) for a, b, _ in gate.denial_cues(text[cut:])}
    assert {span for span in whole if span[0] >= cut} <= tail, (text.encode("unicode_escape"), cut)


def test_overlapping_entries_cannot_happen_in_one_view() -> None:
    # C-P7: a tail entry needs a closer right after its last word and a head entry a space
    # after its first word, so two entries never share a word and the scan order is moot.
    assert _admitted("chân không gian") and _admitted("trên không khí")
    assert denial_cue_spans("chân không gian, không") == ((17, 22),)
    assert not _admitted("không không khí")
    assert denial_cue_spans("chân không không gian") == ((5, 10),)  # the first ``không`` is a cue


# --- 10: U+0345 (COMBINING GREEK YPOGEGRAMMENI) -------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "no" + YPOGEGRAMMENI + " hat",
        "not" + YPOGEGRAMMENI + " red",
        "without" + YPOGEGRAMMENI + " a hat",
        "ban" + YPOGEGRAMMENI + " hats",
        "n" + YPOGEGRAMMENI + "o hat",
        "n " + YPOGEGRAMMENI + "o hat",
        "z " + YPOGEGRAMMENI + "e r o",
        YPOGEGRAMMENI + "no hat",
        "N" + YPOGEGRAMMENI + "O",
        "none" + YPOGEGRAMMENI,
        "không" + YPOGEGRAMMENI + " có nón",
        "dont" + YPOGEGRAMMENI,
        "no" + YPOGEGRAMMENI + YPOGEGRAMMENI + " hat",
    ],
)
def test_u0345_fused_to_a_latin_cue_word_still_refuses(text: str) -> None:
    assert denial_refusal(text) is not None, text.encode("unicode_escape")
    # G5: ``keyword_refusal`` reads no cue, so only the cue-table entry point refuses here.


def test_u0345_at_every_position_of_every_english_cue_refuses() -> None:
    for cue in sorted(_ZERO_WORDS | _ENGLISH_NEGATION | _LIFTABLE_CUES):
        for position in range(len(cue) + 1):
            text = cue[:position] + YPOGEGRAMMENI + cue[position:] + " hat"
            assert denial_refusal(text) is not None, (cue, position)


def test_a_greek_token_keeps_its_skeleton() -> None:
    alpha = "\N{GREEK SMALL LETTER ALPHA}"
    iota = "\N{GREEK SMALL LETTER IOTA}"
    for text in (
        alpha + YPOGEGRAMMENI,
        "\N{GREEK SMALL LETTER ALPHA WITH YPOGEGRAMMENI}",
        "\N{GREEK SMALL LETTER OMEGA WITH PERISPOMENI AND YPOGEGRAMMENI}",
        "\N{GREEK SMALL LETTER OMEGA WITH YPOGEGRAMMENI}",
        iota + YPOGEGRAMMENI,
        "\N{MATHEMATICAL BOLD SMALL ALPHA}" + YPOGEGRAMMENI,  # Greek by decomposition: untouched
        "\N{MATHEMATICAL BOLD SMALL ETA}" + YPOGEGRAMMENI + "\N{MATHEMATICAL BOLD SMALL IOTA}",
    ):
        token = gate._tokens(text)[0]
        assert token.skeleton == gate._skeleton(gate._fold(token.raw)), text.encode(
            "unicode_escape"
        )
        assert "i" in token.skeleton, text.encode("unicode_escape")  # iota still reads as ``i``


def test_u0345_sweep_no_combining_mark_hides_a_cue_in_a_latin_token() -> None:
    # Class sweep (enumerated at run time, Unicode data version in the message): every
    # Mn/Mc/Me character inserted into a Latin cue word leaves the skeleton of the word, or
    # the result is a composed listed word (``no`` + acute is ``nó``).
    version = unicodedata.unidata_version
    listed = {unicodedata.normalize("NFC", word) for word in gate._NO_FAMILY_WORDS}
    for code in range(0x110000):
        character = chr(code)
        if unicodedata.category(character) not in {"Mn", "Mc", "Me"}:
            continue
        for template in ("no{} hat", "n{}o hat", "not{} red", "{}without hat", "wi{}thout a hat"):
            text = template.format(character)
            first = unicodedata.normalize("NFC", text).casefold().split(" ")[0]
            if first in listed:
                continue
            assert denial_refusal(text) is not None, (version, text.encode("unicode_escape"))


def test_the_spacing_greek_ypogegrammeni_cannot_hide_a_cue() -> None:
    # U+037A (Lm) is NFKC "space + U+0345" and a letter to the tokenizer, so it is the same
    # mark in another encoding (found by the encoding sweep below, not by the Mn sweep).
    for text in (
        "no\N{GREEK YPOGEGRAMMENI} hat",
        "without\N{GREEK YPOGEGRAMMENI}",
        "n\N{GREEK YPOGEGRAMMENI}o",
        "ban\N{GREEK YPOGEGRAMMENI} hats",
    ):
        assert denial_refusal(text) is not None, text.encode("unicode_escape")


def test_every_encoding_of_the_iota_subscript_reads_as_no_letter_in_a_latin_token() -> None:
    # Encoding sweep (run time; Unicode data version in the message): every code point whose
    # compatibility decomposition holds U+0345 (itself, U+037A and the precomposed Greek letters
    # with iota subscript) leaves the skeleton of ``n<c>t`` equal to the skeleton of the same
    # word with the mark removed from the decomposition; the letters may be compatibility
    # forms (math bold, circled, fullwidth), which are Latin by their decomposition (review R1).
    version = unicodedata.unidata_version
    letters = (
        ("n", "t"),
        ("\N{MATHEMATICAL BOLD SMALL N}", "\N{MATHEMATICAL BOLD SMALL T}"),
        ("\N{CIRCLED LATIN SMALL LETTER N}", "\N{CIRCLED LATIN SMALL LETTER T}"),
        ("\N{FULLWIDTH LATIN SMALL LETTER N}", "\N{FULLWIDTH LATIN SMALL LETTER T}"),
    )
    marks = 0
    for code in range(0x110000):
        character = chr(code)
        plain = unicodedata.normalize("NFKD", character)
        if YPOGEGRAMMENI not in plain:
            continue
        marks += 1
        for left, right in letters:
            expected = gate._skeleton(gate._fold(left + plain.replace(YPOGEGRAMMENI, "") + right))
            got = gate._tokens(left + character + right)[0].skeleton
            assert got == expected, (version, hex(code), left.encode("unicode_escape"), got)
    assert marks >= 2, version


def test_no_other_character_adds_a_letter_to_a_latin_token_invisibly() -> None:
    # The sweep behind the U+0345 fix: among combining marks only U+0345 folds to a letter.
    version = unicodedata.unidata_version
    adders = [
        hex(code)
        for code in range(0x110000)
        if unicodedata.category(chr(code)) in {"Mn", "Mc", "Me"}
        and any(item.isalpha() for item in gate._fold(chr(code)))
    ]
    assert adders == [hex(0x345)], version


# --- 11: the mark beside a compatibility-form Latin letter (review R1) ---------------------------

_MARK_ENCODINGS = (YPOGEGRAMMENI, "\N{GREEK YPOGEGRAMMENI}")
_NEGATORS = ("no", "not", "without", "không")
_FAMILIES = {
    "math bold": 0x1D41A,
    "math bold script": 0x1D4EA,
    "math fraktur": 0x1D51E,
    "math double-struck": 0x1D552,
    "math sans-serif": 0x1D5EE,
    "math monospace": 0x1D68A,
    "circled": 0x24D0,
    "fullwidth": 0xFF41,
}


def _compat_forms() -> dict[str, list[str]]:
    """Every character whose compatibility decomposition is one ASCII small letter, by letter."""

    forms: dict[str, list[str]] = {letter: [] for letter in string.ascii_lowercase}
    for code in range(0x80, 0x110000):
        plain = unicodedata.normalize("NFKD", chr(code))
        if len(plain) == 1 and plain in forms:
            forms[plain].append(chr(code))
    return forms


def _spell(word: str, pick: int, forms: dict[str, list[str]]) -> str:
    """``word`` with each letter drawn from its compatibility forms (``ô`` is ``o`` + U+0302)."""

    return "".join(
        forms[letter][pick % len(forms[letter])] if letter in forms else letter
        for letter in unicodedata.normalize("NFD", word)
    )


def _in_family(base: int, word: str) -> str:
    return "".join(
        chr(base + ord(letter) - ord("a")) if letter in string.ascii_lowercase else letter
        for letter in unicodedata.normalize("NFD", word)
    )


def _marked_variants(form: str) -> list[str]:
    """The form with each encoding of the mark at its end and after its first letter."""

    return [
        form + mark if at_end else form[0] + mark + form[1:]
        for mark in _MARK_ENCODINGS
        for at_end in (True, False)
    ]


@pytest.mark.parametrize("negator", _NEGATORS)
@pytest.mark.parametrize("family", sorted(_FAMILIES))
def test_a_compatibility_form_negator_with_the_mark_refuses_like_the_plain_text(
    family: str, negator: str
) -> None:
    base = _FAMILIES[family]
    for offset, letter in enumerate(string.ascii_lowercase):  # the table is what its name says
        assert unicodedata.normalize("NFKD", chr(base + offset)) == letter, family
    form = _in_family(base, negator)
    assert not form.isascii()
    assert gate.denial_cues(form + " hat"), (family, negator)  # the plain form refuses
    for marked in _marked_variants(form):
        text = marked + " hat"
        assert gate.denial_cues(text), (family, negator, text.encode("unicode_escape"))
        assert denial_refusal(text) is not None, text.encode("unicode_escape")


def test_every_compatibility_letter_form_keeps_the_cue_when_the_mark_is_added() -> None:
    # Class sweep (run time, Unicode data version in the message): each negator spelled with
    # characters whose NFKD is one ASCII letter (math, circled, fullwidth, modifier,
    # superscript, subscript and the other compatibility letters), mixed per letter. Whenever
    # the plain spelling refuses, the spelling with the mark in any encoding does too.
    version = unicodedata.unidata_version
    forms = _compat_forms()
    widest = max(len(found) for found in forms.values())
    refusing = 0
    for negator in _NEGATORS:
        for pick in range(widest):
            form = _spell(negator, pick, forms)
            if not gate.denial_cues(form + " hat"):
                continue
            refusing += 1
            for marked in _marked_variants(form):
                assert gate.denial_cues(marked + " hat"), (
                    version,
                    negator,
                    marked.encode("unicode_escape"),
                )
    assert refusing >= len(_NEGATORS) * 4, version


@pytest.mark.parametrize("negator", _NEGATORS)
def test_a_precomposed_iota_subscript_letter_beside_a_compatibility_negator_is_no_hole(
    negator: str,
) -> None:
    # A precomposed letter holds the mark inside a Greek letter: the verdict equals that of the
    # same text with the plain Greek letter, and the free-standing mark still refuses.
    form = _in_family(0x1D41A, negator)
    for composed in (
        "\N{GREEK SMALL LETTER ALPHA WITH YPOGEGRAMMENI}",
        "\N{GREEK SMALL LETTER ETA WITH YPOGEGRAMMENI}",
        "\N{GREEK SMALL LETTER OMEGA WITH YPOGEGRAMMENI}",
    ):
        base = unicodedata.normalize("NFKD", composed).replace(YPOGEGRAMMENI, "")
        assert len(base) == 1
        assert gate.denial_cues(form + composed + " hat") == gate.denial_cues(
            form + base + " hat"
        ), composed.encode("unicode_escape")
    assert gate.denial_cues(form + YPOGEGRAMMENI + " hat")


def test_a_greek_only_token_with_the_mark_keeps_its_skeleton_beside_latin_text() -> None:
    # Greek by decomposition (math bold alpha) stays untouched; the Latin word next to it is a
    # separate token and keeps its own cue.
    alpha = "\N{MATHEMATICAL BOLD SMALL ALPHA}"
    first = gate._tokens(alpha + YPOGEGRAMMENI + " no")[0]
    assert first.skeleton == gate._skeleton(gate._fold(first.raw))
    assert gate.denial_cues(alpha + YPOGEGRAMMENI + " no hat")
