"""Prompt normalisation and mention windows for automatic concept retrieval (R3-CONCEPT-RETRIEVAL).

The ``word_windows_v1`` mention route reads a free-form prompt in any language without a
model: every span of 1..N words (spaced scripts) or 1..N characters (unspaced scripts) is a
candidate mention; retrieval and the reranker later decide which mention names a concept.

Fail-closed rules:

1. Normalisation removes controls, format characters and every default-ignorable code
   point before NFC, so an invisible character can neither split a negation cue
   (``kh<ZWSP>ông``) nor change a window. Whitespace controls become a space, except the
   newline, which ends a clause.
2. Negation, exclusion and zero-quantity cues come from the existing cue tables
   (``generation_keyword_gate.denial_cues``; language tables, never concept aliases). The
   ``negation_scope`` setting chooses what a cue removes:

   - ``clause``: the whole clause holding it, so a postposed or contrastive negation is
     covered, at the cost of over-excluding affirmative words in that clause;
   - ``phrase_v1``: only the negated phrase (``_cue_scope``). Some gate cues are not read
     as cues at all: a marked Vietnamese syllable that is not a marked table form (``bàn``
     is not ``ban``), a liftable Vietnamese-syllable homograph in a prompt written with
     Vietnamese-only letters (``cà chua``), a listed Vietnamese compound (``không gian``)
     and a liftable cue inside a hyphen compound (``free-reed``). A preposed cue removes
     the text from the cue to the phrase end, ``free``/``less``/``non``/``rather`` remove
     their neighbour words, and every other cue removes its whole phrase. A phrase ends
     at a clause delimiter or a contrast word (``but``, ``nhưng``, ...).
3. The cue tables cover Latin letters up to Vietnamese and the CJK unified ideographs only.
   A clause holding any other letter cannot be proven negation-free; the profile chooses
   ``exclude`` (no window) or ``keep_flagged`` (windows marked ``negation_unverifiable``).
4. Windows never cross a clause delimiter, an excluded span or a boundary between spaced
   and unspaced runs.
5. More windows than the profile limit refuse the prompt (``window_limit_exceeded``);
   windows are never truncated, which would silently drop the later mentions.
6. A prompt written without any Latin mark cannot tell a Vietnamese negator from another
   syllable ("chua" is "chưa" or "chùa", "bo" is "bỏ" or "bộ"). The
   ``unaccented_cue_spans`` setting chooses what a one-word ASCII cue that is also a
   Vietnamese syllable does there (``phrase_v1`` only): ``exclude`` keeps rule 2;
   ``keep_flagged`` still excludes its scope from the plan, and also cuts the part of that
   scope no other cue covers into ``ambiguous_windows`` marked ``negation_ambiguous``.
   They only add candidates: ``windows``, ``excluded``, ``segments`` and ``refusal`` are the
   same as under ``exclude``. When they would exceed the window limit, none is added
   (``ambiguous_window_limit``). A concept they alone support must pass a negation check
   before ``concept_decision.decide_concepts`` accepts it.

The trigram fold (``trigram_fold``) is the folded copy for the typo channel. It removes
combining marks only after a Latin base letter (plus ``đ``→``d`` and case folding), so
Thai, Lao, Khmer and Myanmar keep their vowel and tone signs (research finding F1); the
legacy ``fold_lexical_text`` is unchanged.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from image_correction.auto_reference_negation import (
    ACCENTED_NEGATORS,
    VIETNAMESE_EXCLUSIONS,
    vietnamese_syllable,
)
from image_correction.generation_keyword_gate import denial_cue_spans, denial_cues, skeleton_text
from image_correction.knowledge_unicode import is_default_ignorable, letter_script_family

UncoveredScriptNegation = Literal["exclude", "keep_flagged"]
NegationScope = Literal["clause", "phrase_v1"]
UnaccentedCueSpans = Literal["exclude", "keep_flagged"]
WindowKind = Literal["words", "characters", "whole"]

# Protocol-bound reason codes of the mention stage.
NEGATED_SCOPE_EXCLUDED: Final = "negated_scope_excluded"
NEGATION_UNVERIFIABLE_SCRIPT: Final = "negation_unverifiable_script"
WINDOW_LIMIT_EXCEEDED: Final = "window_limit_exceeded"
NO_MENTIONS: Final = "no_mentions"
AMBIGUOUS_UNACCENTED_CUE: Final = "ambiguous_unaccented_cue"
AMBIGUOUS_WINDOW_LIMIT: Final = "ambiguous_window_limit"

# Protocol-bound: characters that end a clause (ASCII and CJK/fullwidth punctuation, line
# and paragraph separators, brackets). A clause is the negation scope and the window bound.
_CLAUSE_DELIMITERS: Final = frozenset(
    ",;.!?:()[]{}\n\u2028\u2029"
    "\uff0c\u3001\u3002\uff1b\uff01\uff1f\uff1a\uff08\uff09"
    "\u3010\u3011\u300c\u300d\u300e\u300f\u2026"
)
# Safety-bound mirror of ``generation_keyword_gate._LATIN_RANGES`` and ``_CJK_RANGE``: the
# letters whose negation cues are listed. A parity test pins both copies equal.
_CUE_LATIN_RANGES: Final = (
    (0x41, 0x5A),
    (0x61, 0x7A),
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0x24F),
    (0x1E00, 0x1EFF),
)
_CUE_CJK_RANGE: Final = (0x4E00, 0x9FFF)
# Protocol-bound (research row R9): Unicode character-name prefixes of the scripts written
# without word spaces. Names are stable under the Unicode name stability policy; the
# standard library has no Script property. Hangul is spaced and is read as words.
_UNSPACED_NAME_PREFIXES: Final = (
    "CJK UNIFIED IDEOGRAPH",
    "CJK COMPATIBILITY IDEOGRAPH",
    "IDEOGRAPHIC ITERATION MARK",
    "HIRAGANA",
    "KATAKANA",
    "HALFWIDTH KATAKANA",
    "BOPOMOFO",
    "THAI ",
    "LAO ",
    "KHMER ",
    "MYANMAR ",
)
# Letters with no canonical decomposition that the trigram fold maps explicitly.
_FOLD_LETTERS: Final = str.maketrans({"\N{LATIN SMALL LETTER D WITH STROKE}": "d"})


def _nfc(*words: str) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", word) for word in words)


def _word_set(*groups: str) -> frozenset[str]:
    return frozenset(word for group in groups for word in group.split())


# Safety-bound mirror of ``generation_keyword_gate._VIETNAMESE_ACCENTED`` and, with the
# foreign accented negators, of ``_ACCENTED_CUES``: under ``phrase_v1`` a marked Vietnamese
# syllable is a cue only by exact membership. Parity tests pin both copies equal.
_VIETNAMESE_MARKED_CUES: Final = (
    _nfc("không", "chẳng", "chưa", "đừng", "chớ", "chả", "vắng", "thiếu", "cấm", "tránh")
    | _nfc("xóa", "xoá")
    | VIETNAMESE_EXCLUSIONS
)
_MARKED_CUES: Final = ACCENTED_NEGATORS | _VIETNAMESE_MARKED_CUES
# The marked Vietnamese cue table, read by ``negation_checks`` for its typed-form guards.
VIETNAMESE_MARKED_CUES: Final = _VIETNAMESE_MARKED_CUES
# Safety-bound: the unmarked "khong" stays a cue even in a prompt with Vietnamese-only
# letters, where it is far more likely a typo of "không" than a word of its own.
_KEPT_PLAIN_CUES: Final = frozenset({"khong"})
# Safety-bound (Vietnamese orthography): letters that only Vietnamese uses among the covered
# languages (d with stroke, a with breve, o and u with horn, i and u with tilde, and the
# Latin Extended Additional block of stacked marks). A prompt holding one is read as
# Vietnamese for the homograph rule D2.
_VIETNAMESE_LETTERS: Final = frozenset("đăơưĩũ")
_VIETNAMESE_BLOCK: Final = (0x1EA0, 0x1EF9)
# Safety-bound: marked Vietnamese two-syllable words holding a cue syllable that negate
# nothing (space, air, aviation, girl, forbidden palace, out of, grilled pork dishes,
# deserted, outskirts, maternal grandparents, pesticide). Marked forms only: an unmarked
# spelling is ambiguous ("khong lo" is "khổng lồ" or "không lo").
_NOT_CUE_PAIRS: Final = _nfc(
    "không gian",
    "không khí",
    "không trung",
    "không quân",
    "hàng không",
    "trên không",
    "chân không",
    "thiếu nữ",
    "thiếu niên",
    "thiếu nhi",
    "thiếu úy",
    "thiếu uý",
    "thiếu tá",
    "thiếu tướng",
    "cung cấm",
    "cấm thành",
    "ra khỏi",
    "bún chả",
    "chả cá",
    "chả giò",
    "chả lụa",
    "chả quế",
    "chả mực",
    "chả chiên",
    "chả nướng",
    "vắng vẻ",
    "vắng lặng",
    "ngoại ô",
    "ngoại thành",
    "ngoại thất",
    "ngoại cảnh",
    "ngoại hình",
    "bà ngoại",
    "ông ngoại",
    "trừ sâu",
)
# Safety-bound: privative Vietnamese compounds (wireless, stainless, sleeveless, collarless,
# unsweetened): the cue negates only the next syllable, so only the pair is removed.
_PRIVATIVE_PAIRS: Final = _nfc("không dây", "không gỉ", "không tay", "không cổ", "không đường")
# Safety-bound: preposed cues (ASCII skeletons) whose object follows them: prepositions,
# determiners, imperatives, -ing forms, nouns read with "of", and the preverbal negators of
# Vietnamese and Indonesian. Their scope runs from the cue to the phrase end. Cues that can
# follow their object ("not", "nicht", "removed", "missing", "tidak", "khỏi") are left out.
_FORWARD_CUES: Final = _word_set(
    "no without sans minus except excepting excluding unless neither nor devoid",
    "skip skipping drop dropping delete deleting deletion erase erasing remove removing",
    "removal omit omitting omission avoid avoiding avoidance exclude exclusion lack",
    "lacking prohibit prohibiting prohibition forbid forbidding deny ban banning absence",
    "exception",
    "ohne kein keine keinen keinem keiner keines ausser",
    "sin ningun ninguna ninguno ningunos ningunas excepto salvo",
    "senza nessun nessuna nessuno tranne eccetto fuorche",
    "sem nenhum nenhuma nenhuns nenhumas exceto",
    "aucun aucune aucuns aucunes sauf hormis excepte",
    "zonder geen behalve",
    "tanpa kecuali selain bukan jangan belum",
    "khong chang chua dung cho cha thieu vang tru ngoai bo mien xoa ko hok cam tranh",
)
# Safety-bound: open-class cues that govern a neighbour word ("sugar free", "less crowded",
# "non alcoholic", "rather large"); before "of", "from" or "than" they govern the rest of
# the phrase.
_ADJACENT_CUES: Final = frozenset({"free", "less", "non", "rather"})
_ADJACENT_EXTENDERS: Final = frozenset({"of", "from", "than"})
# Safety-bound: unambiguous contrast conjunctions (casefolded NFC, marks exact) that end a
# negated phrase. "and"/"và" are no boundary (coordination distributes a negation), nor are
# prepositions or ambiguous words ("ma", "mà", "còn", "song", "yet", unmarked "nhung").
_CONTRAST_WORDS: Final = _nfc(
    "but",
    "however",
    "whereas",
    "although",
    "though",
    "nhưng",
    "mais",
    "pero",
    "porém",
    "però",
    "invece",
    "aber",
    "sondern",
    "jedoch",
    "maar",
    "echter",
    "tetapi",
    "tapi",
    "namun",
    "melainkan",
    "sedangkan",
)
_CONTRAST_PAIRS: Final = _nfc("tuy nhiên")
# Safety-bound: the Vietnamese topic marker; an object before it may be the one negated
# after it ("áo dài thì không cần"), so a cue after it covers its whole phrase.
_TOPIC_MARKERS: Final = _nfc("thì")
# Protocol-bound: hyphens that join a compound word (hyphen-minus, hyphen, non-breaking).
_HYPHENS: Final = frozenset("-\N{HYPHEN}\N{NON-BREAKING HYPHEN}")


@dataclass(frozen=True)
class NormalizedQuery:
    """The prompt as retrieval reads it; ``folded`` is a separate copy for the trigram channel."""

    text: str
    folded: str
    removed_characters: int


@dataclass(frozen=True)
class MentionWindow:
    """One candidate mention: ``text`` is ``query.text[start:end]``."""

    start: int
    end: int
    text: str
    folded: str
    kind: WindowKind
    units: int
    negation_unverifiable: bool
    negation_ambiguous: bool


@dataclass(frozen=True)
class ExcludedSpan:
    """Text no plan window may touch (a negated scope or an unverifiable clause), or, in
    ``MentionPlan.ambiguous``, a scope cut into ambiguous windows (rule 6)."""

    start: int
    end: int
    reason: str


@dataclass(frozen=True)
class MentionPlan:
    """Windows, exclusions and ``segments``: the maximal kept spans (whitespace-trimmed, each
    with a letter or digit) that windows are cut from; a refused plan keeps no segment.
    ``ambiguous`` and ``ambiguous_windows`` are the rule-6 additions (empty under
    ``exclude``); ``refusal`` describes ``windows`` only."""

    query: NormalizedQuery
    windows: tuple[MentionWindow, ...]
    excluded: tuple[ExcludedSpan, ...]
    refusal: str | None
    segments: tuple[tuple[int, int], ...]
    ambiguous: tuple[ExcludedSpan, ...]
    ambiguous_windows: tuple[MentionWindow, ...]


def _removed(character: str) -> bool:
    category = unicodedata.category(character)
    if category == "Cc":
        return not character.isspace()
    return category in {"Cf", "Cs"} or is_default_ignorable(character)


def normalize_query(value: str) -> NormalizedQuery:
    """NFC text without invisible characters, and its trigram fold."""

    if not isinstance(value, str):
        raise TypeError("prompt must be a string")
    kept: list[str] = []
    removed = 0
    for character in value:
        if _removed(character):
            removed += 1
        elif character != "\n" and unicodedata.category(character) == "Cc":
            kept.append(" ")
        else:
            kept.append(character)
    text = unicodedata.normalize("NFC", "".join(kept))
    return NormalizedQuery(text=text, folded=trigram_fold(text), removed_characters=removed)


def trigram_fold(value: str) -> str:
    """Case-folded NFC text without the combining marks of Latin letters; ``đ``→``d``."""

    decomposed = unicodedata.normalize("NFD", value.casefold().translate(_FOLD_LETTERS))
    kept: list[str] = []
    latin_base = False
    for character in decomposed:
        if unicodedata.category(character).startswith("M"):
            if not latin_base:
                kept.append(character)
            continue
        latin_base = character.isalpha() and letter_script_family(character) == "LATIN"
        kept.append(character)
    return unicodedata.normalize("NFC", "".join(kept))


def _unspaced(character: str) -> bool:
    return unicodedata.name(character, "").startswith(_UNSPACED_NAME_PREFIXES)


def _cue_covered(character: str) -> bool:
    code = ord(character)
    return any(first <= code <= last for first, last in (*_CUE_LATIN_RANGES, _CUE_CJK_RANGE))


def _clauses(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for position, character in enumerate(text):
        if character in _CLAUSE_DELIMITERS:
            if position > start:
                spans.append((start, position))
            start = position + 1
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def _fold(value: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFKC", value).casefold())


def _word_character(character: str) -> bool:
    return character.isalnum() or unicodedata.category(character).startswith("M")


def _letter_word(span: str) -> bool:
    return bool(span) and all(
        (character.isalpha() or unicodedata.category(character).startswith("M"))
        and not _unspaced(character)
        for character in span
    )


def _word_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start: int | None = None
    for position, character in enumerate(text):
        if _word_character(character):
            if start is None:
                start = position
        elif start is not None:
            spans.append((start, position))
            start = None
    if start is not None:
        spans.append((start, len(text)))
    return spans


def _hyphen_compound(text: str, start: int, end: int) -> tuple[int, int]:
    """The hyphen-joined compound word around ``text[start:end]`` (itself when none)."""

    low, high = start, end
    while low >= 2 and text[low - 1] in _HYPHENS and _word_character(text[low - 2]):
        low -= 2
        while low > 0 and _word_character(text[low - 1]):
            low -= 1
    while high + 1 < len(text) and text[high] in _HYPHENS and _word_character(text[high + 1]):
        high += 2
        while high < len(text) and _word_character(text[high]):
            high += 1
    return low, high


def _vietnamese_prompt(text: str) -> bool:
    return any(
        character in _VIETNAMESE_LETTERS
        or _VIETNAMESE_BLOCK[0] <= ord(character) <= _VIETNAMESE_BLOCK[1]
        for character in text.casefold()
    )


def _read_as_cue(folded: str, *, liftable: bool, vietnamese: bool) -> bool:
    """Rules D1 and D2: whether a one-word gate cue is read as a cue under ``phrase_v1``.

    D1: a marked Vietnamese syllable is a cue only as an exact marked table form, never
    through its ASCII skeleton ("bàn" is not "ban", "nô" is not "no"). D2: in a prompt with
    Vietnamese-only letters, a cue the gate calls liftable (it has a content sense) that is
    also a Vietnamese syllable is that syllable ("cà chua", "hoa mai", "não"), except
    "khong". Every other gate cue stays a cue.
    """

    syllable = vietnamese_syllable(folded)
    if not folded.isascii() and syllable:
        if folded in _VIETNAMESE_MARKED_CUES:
            return True
        return folded in ACCENTED_NEGATORS and not (vietnamese and liftable)
    if folded.isascii() and syllable and vietnamese and liftable:
        return folded in _KEPT_PLAIN_CUES
    return True


@dataclass(frozen=True)
class _Prompt:
    """Word spans, folded words and phrase boundaries of one prompt (``phrase_v1``)."""

    text: str
    words: tuple[tuple[int, int], ...]
    folded: tuple[str, ...]
    boundaries: tuple[tuple[int, int], ...]
    vietnamese: bool

    @classmethod
    def of(cls, text: str, cues: Iterable[tuple[int, int]]) -> _Prompt:
        words = tuple(_word_spans(text))
        folded = tuple(_fold(text[start:end]) for start, end in words)
        contrast = [words[index] for index, word in enumerate(folded) if word in _CONTRAST_WORDS]
        contrast += [
            (words[index][0], words[index + 1][1])
            for index in range(len(words) - 1)
            if f"{folded[index]} {folded[index + 1]}" in _CONTRAST_PAIRS
            and _spaced(text, words[index][1], words[index + 1][0])
        ]
        spans = list(cues)
        # A contrast word inside a cue ("all but", "but for") is part of the cue.
        boundaries = [
            (low, high)
            for low, high in contrast
            if not any(low < end and start < high for start, end in spans)
        ]
        boundaries += [
            (position, position + 1)
            for position, character in enumerate(text)
            if character in _CLAUSE_DELIMITERS
        ]
        return cls(text, words, folded, tuple(sorted(boundaries)), _vietnamese_prompt(text))

    def phrase(self, start: int, end: int) -> tuple[int, int]:
        low = max((high for _, high in self.boundaries if high <= start), default=0)
        high = min((low for low, _ in self.boundaries if low >= end), default=len(self.text))
        return low, high

    def index(self, start: int, end: int) -> int | None:
        return next((i for i, word in enumerate(self.words) if word == (start, end)), None)


def _spaced(text: str, low: int, high: int) -> bool:
    return low < high and all(
        character.isspace() and character not in _CLAUSE_DELIMITERS for character in text[low:high]
    )


def _cue_scope(prompt: _Prompt, start: int, end: int, liftable: bool) -> tuple[int, int] | None:
    """The span one gate cue removes under ``phrase_v1``, or None when it is no cue."""

    text = prompt.text
    span = text[start:end]
    low, high = prompt.phrase(start, end)
    if not _letter_word(span):
        # A two-word cue ("rather than") or "w/o" is preposed; a CJK run, a zero numeral
        # or anything spanning a delimiter covers its whole phrase.
        delimited = any(character in _CLAUSE_DELIMITERS for character in span)
        preposed = "/" in span or len(skeleton_text(span).split()) == 2
        if preposed and not delimited and _followed(prompt, end, high):
            return start, high
        return low, high
    compound = _hyphen_compound(text, start, end)
    if compound != (start, end):
        # Whole-word rule: the word is the hyphen compound. A liftable cue in it is an
        # open-class part ("free-reed", "grille-less", "non-rigid", like "stainless");
        # a never-lifted one negates the compound only ("no-hat").
        return None if liftable else compound
    if not _read_as_cue(_fold(span), liftable=liftable, vietnamese=prompt.vietnamese):
        return None
    index = prompt.index(start, end)
    words, folded = prompt.words, prompt.folded
    if index is not None:
        if (
            index > 0
            and _spaced(text, words[index - 1][1], start)
            and f"{folded[index - 1]} {folded[index]}" in _NOT_CUE_PAIRS
        ):
            return None
        if index + 1 < len(words) and _spaced(text, end, words[index + 1][0]):
            pair = f"{folded[index]} {folded[index + 1]}"
            if pair in _NOT_CUE_PAIRS:
                return None
            if pair in _PRIVATIVE_PAIRS:
                return start, words[index + 1][1]
    skeleton = skeleton_text(span)
    if skeleton in _ADJACENT_CUES and index is not None:
        before = words[index - 1][0] if index > 0 and words[index - 1][0] >= low else start
        if index + 1 < len(words) and words[index + 1][1] <= high:
            if folded[index + 1] in _ADJACENT_EXTENDERS:
                # "a cake free of sugar": the object follows; the word before is kept.
                return start, high
            return before, words[index + 1][1]
        return before, end
    topic = any(
        low <= word[0] and word[1] <= start and folded[i] in _TOPIC_MARKERS
        for i, word in enumerate(words)
    )
    if skeleton in _FORWARD_CUES and not topic and _followed(prompt, end, high):
        return start, high
    return low, high


def _followed(prompt: _Prompt, end: int, high: int) -> bool:
    """Whether a word follows ``end`` before the phrase end ``high``."""

    return any(end <= low and word_end <= high for low, word_end in prompt.words)


def _merge(scopes: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for low, high in sorted(scopes):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return merged


def _subtract(
    spans: Iterable[tuple[int, int]], removed: Sequence[tuple[int, int]]
) -> list[tuple[int, int]]:
    """The parts of ``spans`` outside every span of ``removed``."""

    pieces: list[tuple[int, int]] = []
    for low, high in spans:
        position = low
        for cut_low, cut_high in sorted(removed):
            if cut_high <= position or high <= cut_low:
                continue
            if position < cut_low:
                pieces.append((position, cut_low))
            position = max(position, cut_high)
        if position < high:
            pieces.append((position, high))
    return pieces


def unaccented_prompt(text: str) -> bool:
    """Rule 6: no Latin letter of ``text`` carries a mark and none is ``đ``."""

    return trigram_fold(text) == unicodedata.normalize("NFC", text.casefold())


def word_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Offsets of the words of ``text``: maximal runs of letters, digits and marks."""

    return tuple(_word_spans(text))


def non_cue_pair_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Offsets of every listed marked two-word non-cue pair of ``text`` ("không gian",
    "bún chả"): the pairs ``phrase_v1`` reads as no cue, matched exactly and space-joined."""

    words = _word_spans(text)
    folded = [_fold(text[start:end]) for start, end in words]
    return tuple(
        (words[index][0], words[index + 1][1])
        for index in range(len(words) - 1)
        if f"{folded[index]} {folded[index + 1]}" in _NOT_CUE_PAIRS
        and _spaced(text, words[index][1], words[index + 1][0])
    )


def _ambiguous_cue(span: str) -> bool:
    """Rule 6: a one-word ASCII cue that is also a Vietnamese syllable ("chua", "bo")."""

    return span.isascii() and _letter_word(span) and vietnamese_syllable(span)


def _phrase_scopes(
    text: str, *, flag_unaccented: bool
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Merged ``phrase_v1`` scopes of every gate cue of ``text``, in order, and the rule-6
    ambiguous parts: scopes of ambiguous cues outside every other cue's scope."""

    liftable: dict[tuple[int, int], bool] = {}
    for start, end, key in denial_cues(text):
        # A span is liftable only when no view reports it as never lifted.
        liftable[(start, end)] = liftable.get((start, end), True) and key is not None
    if not liftable:
        return [], []
    prompt = _Prompt.of(text, liftable)
    unaccented = flag_unaccented and unaccented_prompt(text)
    certain: list[tuple[int, int]] = []
    ambiguous: list[tuple[int, int]] = []
    for (start, end), lift in liftable.items():
        scope = _cue_scope(prompt, start, end, lift)
        if scope is None:
            continue
        if unaccented and _ambiguous_cue(text[start:end]):
            ambiguous.append(scope)
        else:
            certain.append(scope)
    merged = _merge(certain + ambiguous)
    return merged, _subtract(_merge(ambiguous), _merge(certain))


_RunKind = Literal["words", "characters"]


def _runs(text: str, start: int, end: int) -> list[tuple[_RunKind, list[tuple[int, int]]]]:
    """Runs of one clause as (kind, unit spans).

    A word is a maximal run of letters, digits and marks; an unspaced character is one
    unit with its marks. Separators join words of one run but end a character run.
    """

    runs: list[tuple[_RunKind, list[tuple[int, int]]]] = []
    kind: _RunKind | None = None
    units: list[tuple[int, int]] = []

    def close() -> None:
        nonlocal kind, units
        if kind is not None and units:
            runs.append((kind, units))
        kind, units = None, []

    position = start
    while position < end:
        character = text[position]
        mark = unicodedata.category(character).startswith("M")
        unit_kind: _RunKind
        if _unspaced(character) and not mark:
            unit_kind = "characters"
        elif character.isalnum() or mark:
            unit_kind = "words"
        else:
            if kind == "characters":
                close()
            position += 1
            continue
        stop = position + 1
        while stop < end:
            following = text[stop]
            if unicodedata.category(following).startswith("M") or (
                unit_kind == "words" and following.isalnum() and not _unspaced(following)
            ):
                stop += 1
            else:
                break
        if unit_kind != kind:
            close()
            kind = unit_kind
        units.append((position, stop))
        position = stop
    close()
    return runs


def _window_count(length: int, largest: int) -> int:
    return sum(length - size + 1 for size in range(1, min(largest, length) + 1))


def _positive(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def word_windows(
    query: NormalizedQuery,
    *,
    max_words: int,
    max_unspaced_characters: int,
    max_windows: int,
    include_whole_prompt: bool,
    uncovered_script_negation: UncoveredScriptNegation,
    negation_scope: NegationScope,
    unaccented_cue_spans: UnaccentedCueSpans,
) -> MentionPlan:
    """The ``word_windows_v1`` mention plan of a normalised prompt (module rules 2-6)."""

    if not isinstance(query, NormalizedQuery):
        raise TypeError("query must be a NormalizedQuery")
    _positive("max_words", max_words)
    _positive("max_unspaced_characters", max_unspaced_characters)
    _positive("max_windows", max_windows)
    if not isinstance(include_whole_prompt, bool):
        raise ValueError("include_whole_prompt must be a boolean")
    if uncovered_script_negation not in ("exclude", "keep_flagged"):
        raise ValueError("uncovered_script_negation must be exclude or keep_flagged")
    if negation_scope not in ("clause", "phrase_v1"):
        raise ValueError("negation_scope must be clause or phrase_v1")
    if unaccented_cue_spans not in ("exclude", "keep_flagged"):
        raise ValueError("unaccented_cue_spans must be exclude or keep_flagged")
    phrase = negation_scope == "phrase_v1"
    if unaccented_cue_spans == "keep_flagged" and not phrase:
        # The clause scope removes whole clauses; rule 6 is defined on phrase scopes only.
        raise ValueError("unaccented_cue_spans keep_flagged needs negation_scope phrase_v1")
    text = query.text
    cues = () if phrase else denial_cue_spans(text)
    scopes, ambiguous_scopes = (
        _phrase_scopes(text, flag_unaccented=unaccented_cue_spans == "keep_flagged")
        if phrase
        else ([], [])
    )
    excluded: list[ExcludedSpan] = []
    kept: list[tuple[int, int, bool]] = []
    ambiguous_kept: list[tuple[int, int, bool]] = []
    for start, end in _clauses(text):
        if any(low < end and start < high for low, high in cues):
            excluded.append(ExcludedSpan(start, end, NEGATED_SCOPE_EXCLUDED))
            continue
        uncovered = any(
            character.isalpha() and not _cue_covered(character) for character in text[start:end]
        )
        if uncovered and uncovered_script_negation == "exclude":
            excluded.append(ExcludedSpan(start, end, NEGATION_UNVERIFIABLE_SCRIPT))
            continue
        # Under ``phrase_v1`` the clause is cut around its negated scopes.
        position = start
        for low, high in scopes:
            if high <= start or end <= low:
                continue
            low, high = max(low, start), min(high, end)
            excluded.append(ExcludedSpan(low, high, NEGATED_SCOPE_EXCLUDED))
            if position < low:
                kept.append((position, low, uncovered))
            position = max(position, high)
        if position < end:
            kept.append((position, end, uncovered))
        ambiguous_kept += [
            (max(low, start), min(high, end), uncovered)
            for low, high in ambiguous_scopes
            if low < end and start < high
        ]
    planned, total = _planned(text, kept, max_words, max_unspaced_characters)
    whole: tuple[int, int] | None = None
    stripped = text.strip()
    if include_whole_prompt and not excluded and stripped:
        low = len(text) - len(text.lstrip())
        whole = (low, low + len(stripped))
        # Skip it only when a planned window already equals it: one run spans the prompt
        # and fits its kind's limit (a longer run has no window of its full length).
        if any(
            units[0][0] == whole[0]
            and units[-1][1] == whole[1]
            and len(units) <= (max_words if kind == "words" else max_unspaced_characters)
            for kind, units, _ in planned
        ):
            whole = None
        else:
            total += 1
    if total > max_windows:
        refused = tuple(
            ExcludedSpan(low, high, AMBIGUOUS_WINDOW_LIMIT) for low, high, _ in ambiguous_kept
        )
        return MentionPlan(query, (), tuple(excluded), WINDOW_LIMIT_EXCEEDED, (), refused, ())
    # Rule 6: ambiguous windows are added whole or not at all, never at the plan's expense.
    ambiguous_planned, ambiguous_total = _planned(
        text, ambiguous_kept, max_words, max_unspaced_characters
    )
    fits = total + ambiguous_total <= max_windows
    ambiguous = tuple(
        ExcludedSpan(low, high, AMBIGUOUS_UNACCENTED_CUE if fits else AMBIGUOUS_WINDOW_LIMIT)
        for low, high, _ in ambiguous_kept
    )
    ambiguous_windows = (
        tuple(_cut(text, ambiguous_planned, max_words, max_unspaced_characters, ambiguous=True))
        if fits
        else ()
    )
    windows = _cut(text, planned, max_words, max_unspaced_characters, ambiguous=False)
    if whole is not None:
        span = text[whole[0] : whole[1]]
        unit_total = sum(len(units) for _, units, _ in planned)
        windows.append(
            MentionWindow(
                whole[0],
                whole[1],
                span,
                trigram_fold(span),
                "whole",
                unit_total,
                any(flagged for _, _, flagged in planned),
                False,
            )
        )
    windows.sort(key=lambda window: (window.start, window.end, window.kind))
    if not windows:
        return MentionPlan(
            query, (), tuple(excluded), NO_MENTIONS, (), ambiguous, ambiguous_windows
        )
    segments = []
    for start, end, _ in kept:
        stripped = text[start:end].strip()
        if any(character.isalnum() for character in stripped):
            low = start + len(text[start:end]) - len(text[start:end].lstrip())
            segments.append((low, low + len(stripped)))
    return MentionPlan(
        query,
        tuple(windows),
        tuple(excluded),
        None,
        tuple(segments),
        ambiguous,
        ambiguous_windows,
    )


_Planned = list[tuple[_RunKind, list[tuple[int, int]], bool]]


def _planned(
    text: str, kept: Sequence[tuple[int, int, bool]], max_words: int, max_unspaced: int
) -> tuple[_Planned, int]:
    """The runs of the kept spans and the number of windows they give."""

    planned: _Planned = []
    total = 0
    for start, end, flagged in kept:
        for kind, units in _runs(text, start, end):
            largest = max_words if kind == "words" else max_unspaced
            total += _window_count(len(units), largest)
            planned.append((kind, units, flagged))
    return planned, total


def _cut(
    text: str, planned: _Planned, max_words: int, max_unspaced: int, *, ambiguous: bool
) -> list[MentionWindow]:
    windows: list[MentionWindow] = []
    for kind, units, flagged in planned:
        largest = max_words if kind == "words" else max_unspaced
        for size in range(1, min(largest, len(units)) + 1):
            for first in range(len(units) - size + 1):
                low, high = units[first][0], units[first + size - 1][1]
                span = text[low:high]
                windows.append(
                    MentionWindow(
                        low, high, span, trigram_fold(span), kind, size, flagged, ambiguous
                    )
                )
    windows.sort(key=lambda window: (window.start, window.end, window.kind))
    return windows


__all__ = [
    "AMBIGUOUS_UNACCENTED_CUE",
    "AMBIGUOUS_WINDOW_LIMIT",
    "NEGATED_SCOPE_EXCLUDED",
    "NEGATION_UNVERIFIABLE_SCRIPT",
    "NO_MENTIONS",
    "VIETNAMESE_MARKED_CUES",
    "WINDOW_LIMIT_EXCEEDED",
    "ExcludedSpan",
    "MentionPlan",
    "MentionWindow",
    "NegationScope",
    "NormalizedQuery",
    "UnaccentedCueSpans",
    "UncoveredScriptNegation",
    "WindowKind",
    "non_cue_pair_spans",
    "normalize_query",
    "trigram_fold",
    "unaccented_prompt",
    "word_spans",
    "word_windows",
]
