"""Surface gate for open-vocabulary generation keywords (R3-VOCAB-WIDEN, decision 235).

Generation keywords are no longer limited to a closed content vocabulary. Their authority
is the trusted requirement ledger (``generation_keywords``); this module is the second,
deterministic gate. It never admits a word because it is known: it refuses text that
carries a listed cue and admits everything else that passes the structural checks.

Fail-closed rules for a keyword query (and, in ``generation_subject_refusal``, for the
roster subject):

1. Denial: after NFKC, case folding, confusable folding and diacritic folding, no token
   is a negation, exclusion or zero-quantity cue of the closed lists below, matched on
   whole tokens (``bright`` never matches ``right``), and no numeral has the value zero.
2. Structure: no control, format, private-use, unassigned or default-ignorable
   character; the normalized text is stable under NFKC, non-empty and within the
   configured length; its letters belong to exactly one admitted script family and to
   the letter ranges whose cues are listed (Latin up to Vietnamese, CJK ideographs).
3. Reference safety: no image noun, index marker, numeral or deictic word that could name
   or point at a supplied image.

The cue lists are safety-bound literals, not deployment choices. Provenance: the English,
Vietnamese and Chinese cues are a superset of the reviewed-ledger lexicon
(``reviewed_ledger._NEGATION_MARKERS``, ``_UNSUPPORTED_DENIAL``, ``_ABSENCE_TAINT``, N054);
the other covered languages reuse ``auto_reference_negation`` (``FOREIGN_NEGATORS``,
``ACCENTED_NEGATORS``, ``VIETNAMESE_EXCLUSIONS``); image nouns and deixis follow
``auto_reference_safety``. Accented Vietnamese syllables are matched exactly, so the cue
``chớ`` never refuses ``chó`` (dog); unaccented and non-Vietnamese spellings are matched on
their ASCII skeleton. Over-refusals are recorded in ``tasks/R3_VOCAB_WIDEN_TASK.md``.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal, get_args

from image_correction.auto_reference_negation import (
    ACCENTED_NEGATORS,
    FOREIGN_NEGATORS,
    VIETNAMESE_EXCLUSIONS,
    vietnamese_syllable,
)
from image_correction.auto_reference_safety import skeleton_tokens
from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT
from image_correction.knowledge_auto_bundles import letter_script_families
from image_correction.knowledge_unicode import is_default_ignorable

KeywordScript = Literal["latin", "han"]
KEYWORD_SCRIPTS: Final = frozenset(get_args(KeywordScript))
# Protocol-bound: the knowledge-table family name of each admitted script.
_FAMILY_SCRIPT: Final = {"LATIN": "latin", "HAN": "han"}

# Protocol-bound refusal codes. Denial codes exclude the requirement with
# ``negation_scope_unproven`` (a capped verification gap); the others make the keyword
# ``query_unsupported``.
NEGATION_CUE: Final = "negation_cue"
ZERO_QUANTITY: Final = "zero_quantity"
DENIAL_REFUSALS: Final = frozenset({NEGATION_CUE, ZERO_QUANTITY})
CONTROL_CHARACTER: Final = "control_character"
COMPATIBILITY_FORM: Final = "compatibility_form"
EMPTY_TEXT: Final = "empty_text"
TEXT_TOO_LONG: Final = "text_too_long"
SCRIPT_UNSUPPORTED: Final = "script_unsupported"
SCRIPT_MIXED: Final = "script_mixed"
IMAGE_REFERENCE: Final = "image_reference"
DEIXIS: Final = "deixis"
NUMERAL: Final = "numeral"
SUBJECT_CHARACTER: Final = "subject_character"


def _words(*groups: str) -> frozenset[str]:
    return frozenset(word for group in groups for word in group.split())


def _nfc(words: Iterable[str]) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", word) for word in words)


# Safety-bound: English negation, exclusion and absence cues, matched on the ASCII
# skeleton of every token, so a diacritic or confusable variant ("nö", Cyrillic o) is
# the same cue. Contractions are matched with and without the apostrophe.
_ENGLISH_NEGATION = _words(
    "no not nor never neither without non sans minus instead rather devoid missing",
    "deny denied denies cannot unable ban banned bans banning negative negatives negation",
    "neg exclusion exclusions unwanted undesired unless absent absence",
    "isnt arent wasnt werent dont doesnt didnt wont cant couldnt shouldnt wouldnt",
    "havent hasnt hadnt mustnt neednt aint",
)
# Safety-bound: zero-quantity words of English and the covered languages (skeleton forms).
_ZERO_WORDS = _words(
    "zero zeros zeroes none nothing nobody nowhere nil naught nought null nul nulla cero nol"
)
# Safety-bound: stems and privative suffixes of the reviewed lexicon (lack*, absen*,
# except*, exclud*, avoid*, prohibit*, forbid*, omit*, remov*; *less and *free).
_NEGATION_STEMS = (
    "lack",
    "absen",
    "except",
    "exclud",
    "avoid",
    "prohibit",
    "forbid",
    "omit",
    "remov",
)
_PRIVATIVE_SUFFIXES = ("less", "free")
# Safety-bound: two-word exclusion cues (skeleton tokens in order).
_CUE_BIGRAMS = frozenset(
    {("other", "than"), ("apart", "from"), ("aside", "from"), ("save", "for"), ("but", "for")}
)
# Safety-bound: Vietnamese negation, exclusion and absence cues with their marks (NFC,
# case-folded), matched exactly on a Vietnamese syllable.
_VIETNAMESE_ACCENTED = _nfc(
    ("không", "chẳng", "chưa", "đừng", "chớ", "chả", "vắng", "thiếu")
) | frozenset(VIETNAMESE_EXCLUSIONS)
# Safety-bound: the same Vietnamese cues written without marks, matched on an ASCII token
# (and on the skeleton of a token that is not a Vietnamese syllable).
_VIETNAMESE_PLAIN = _words("khong chang chua dung cho cha vang thieu tru ngoai bo khoi mien")
# Safety-bound: every ASCII cue of the other covered languages (de, es, fr, id, it, nl, pt).
_FOREIGN_PLAIN: Final = frozenset(FOREIGN_NEGATORS) | _VIETNAMESE_PLAIN
_ACCENTED_CUES: Final = frozenset(ACCENTED_NEGATORS) | _VIETNAMESE_ACCENTED
# Safety-bound: Chinese cues of the reviewed lexicon plus the zero numeral words, matched
# as substrings of a CJK run (CJK has no word spaces).
_CJK_NEGATION = ("没有", "沒有", "不", "没", "沒", "别", "別", "无", "無", "非", "勿", "莫", "未")
_CJK_NEGATION_MORE = ("免", "毋", "甭", "否", "缺", "禁", "除")
_CJK_CUES: Final = (*_CJK_NEGATION, *_CJK_NEGATION_MORE)
# Safety-bound: the "w/o" abbreviation of the reviewed lexicon (slash inside the cue).
_SLASH_CUE = re.compile(r"(?<![a-z])w/o(?:ut)?(?![a-z])")
# Safety-bound: nouns that can name or index a supplied image (skeleton forms, English
# and the covered languages), after ``auto_reference_safety``.
_IMAGE_NOUNS = _words(
    "image images img imgs picture pictures pic pics photo photos photograph photographs",
    "screenshot screenshots snapshot snapshots thumbnail thumbnails attachment attachments",
    "attached upload uploads uploaded input inputs reference references ref refs",
    "imagen imagenes foto fotos fotografia fotografias referencia referencias bild bilder",
    "abbildung abbildungen referenz immagine immagini riferimento imagem imagens",
    "afbeelding afbeeldingen plaatje gambar citra",
)
# Safety-bound: image nouns also refused glued to other letters ("image2" splits on the
# digit; "secondimage" and "imagexii" do not).
_GLUED_IMAGE_NOUNS = ("image", "picture", "photo", "screenshot", "snapshot", "thumbnail", "upload")
# Safety-bound: deictic and pronoun words that can point at a supplied image.
_DEIXIS_WORDS = _words(
    "this that these those it its they them their theirs same aforementioned above below",
    "previous prior former latter preceding provided given supplied left right",
)
# Safety-bound: Vietnamese image nouns and deixis with their marks (exact match).
_VIETNAMESE_IMAGE = _nfc(("ảnh", "hình"))
_VIETNAMESE_DEIXIS = _nfc(("này", "kia", "đó", "nó", "ấy"))
# Safety-bound: CJK image and deixis characters (substring match).
_CJK_IMAGE = frozenset("图圖照片像画畫")
_CJK_DEIXIS = frozenset("这這那它此该該")
# Safety-bound: index markers that number an image.
_INDEX_MARKERS = frozenset("#№")
# Apostrophe look-alikes folded to "'" (quotation marks, modifier letters, primes, accents).
_APOSTROPHES = frozenset(
    "'`"
    "\N{LEFT SINGLE QUOTATION MARK}"
    "\N{RIGHT SINGLE QUOTATION MARK}"
    "\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}"
    "\N{MODIFIER LETTER APOSTROPHE}"
    "\N{MODIFIER LETTER PRIME}"
    "\N{PRIME}"
    "\N{ACUTE ACCENT}"
)
_CONTRACTION = re.compile(r"[a-z]+n't")
# Safety-bound: letter ranges whose cues are listed (the reviewed ledger's Latin set and
# the CJK unified ideographs). Any other letter of an admitted family is unsupported.
_LATIN_RANGES = (
    (0x41, 0x5A),
    (0x61, 0x7A),
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0x24F),
    (0x1E00, 0x1EFF),
)
_CJK_RANGE = (0x4E00, 0x9FFF)
# Safety-bound: visible-looking blanks that are not whitespace (braille blank, Hangul
# fillers); they would otherwise glue or split words invisibly.
_BLANK_SYMBOLS = frozenset(
    "\N{BRAILLE PATTERN BLANK}"
    "\N{HANGUL FILLER}"
    "\N{HALFWIDTH HANGUL FILLER}"
    "\N{HANGUL CHOSEONG FILLER}"
    "\N{HANGUL JUNGSEONG FILLER}"
)
# Safety-bound: the non-letter characters a roster subject may hold.
_SUBJECT_PUNCTUATION = frozenset(" -'\N{RIGHT SINGLE QUOTATION MARK}")


@dataclass(frozen=True, slots=True)
class KeywordGate:
    """Configured limits of the gate (``generation_pipeline.retrieval``)."""

    max_characters: int
    scripts: frozenset[str]

    def __post_init__(self) -> None:
        if type(self.max_characters) is not int or self.max_characters < 1:
            raise ValueError("max_characters must be a positive integer")
        if not isinstance(self.scripts, frozenset) or not self.scripts:
            raise ValueError("scripts must be a non-empty frozenset")
        if not self.scripts <= KEYWORD_SCRIPTS:
            raise ValueError("scripts must name admitted keyword scripts only")


@dataclass(frozen=True, slots=True)
class _Token:
    kind: Literal["word", "cjk"]
    start: int
    end: int
    folded: str
    skeleton: str


def _shown(character: str) -> str:
    return unicodedata.normalize("NFKC", character)


def _is_cjk(character: str) -> bool:
    return _CJK_RANGE[0] <= ord(character) <= _CJK_RANGE[1]


def _character_class(character: str) -> str:
    """Class of one raw character by the form NFKC shows: letter, cjk, apostrophe or other."""

    if character in _APOSTROPHES:
        return "apostrophe"
    shown = _shown(character)
    if shown and all(_is_cjk(item) for item in shown):
        return "cjk"
    if any(unicodedata.category(item)[0] in {"L", "M"} for item in shown):
        return "letter"
    return "other"


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", "".join("'" if c in _APOSTROPHES else c for c in text))
    return unicodedata.normalize("NFC", folded.casefold())


def _tokens(text: str, *, ignorable_splits: bool = False) -> list[_Token]:
    """Word and CJK runs with offsets into ``text``.

    An invisible default-ignorable character is either skipped (``n<ZWNJ>o`` reads as
    ``no``) or, with ``ignorable_splits``, a word break (``red<ZWSP>without``); the denial
    scan reads both views. Blank-looking symbols always break words. An apostrophe joins
    letters (``don't``).
    """

    tokens: list[_Token] = []
    kind: str | None = None
    start = 0
    end = 0
    kept: list[str] = []

    def close() -> None:
        nonlocal kind, kept
        if kind is not None:
            raw = "".join(kept).rstrip("'")
            if raw.strip("'"):
                folded = _fold(raw)
                token_kind: Literal["word", "cjk"] = "cjk" if kind == "cjk" else "word"
                tokens.append(_Token(token_kind, start, end, folded, _skeleton(folded)))
        kind, kept = None, []

    for position, character in enumerate(text):
        if character in _BLANK_SYMBOLS:
            close()
            continue
        if is_default_ignorable(character):
            if ignorable_splits:
                close()
            continue
        current = _character_class(character)
        if current == "apostrophe":
            if kind == "letter":
                kept.append("'")
                end = position + 1
                continue
            current = "other"
        if current == "other":
            close()
            continue
        if current != kind:
            close()
            kind, start = current, position
        kept.append(character)
        end = position + 1
    close()
    return tokens


def _views(text: str) -> tuple[list[_Token], list[_Token]]:
    return _tokens(text), _tokens(text, ignorable_splits=True)


def _skeleton(folded: str) -> str:
    return "".join(item for item in skeleton_tokens(folded) if item.isalpha())


def _word_denial(token: _Token) -> str | None:
    folded, skeleton = token.folded, token.skeleton
    # English cues refuse in every spelling variant, including a Vietnamese syllable
    # whose skeleton is "no" or "not" (documented over-refusal).
    if skeleton in _ZERO_WORDS:
        return ZERO_QUANTITY
    if skeleton in _ENGLISH_NEGATION or _CONTRACTION.fullmatch(folded):
        return NEGATION_CUE
    if skeleton.startswith(_NEGATION_STEMS) or skeleton.endswith(_PRIVATIVE_SUFFIXES):
        return NEGATION_CUE
    if folded in _ACCENTED_CUES:
        return NEGATION_CUE
    if folded.isascii():
        return NEGATION_CUE if folded in _FOREIGN_PLAIN else None
    if vietnamese_syllable(folded):
        # A marked Vietnamese syllable is matched exactly ("chó" is not "chớ").
        return None
    return NEGATION_CUE if skeleton in _FOREIGN_PLAIN else None


def _zero_numerals(text: str) -> list[tuple[int, int]]:
    """Spans of numeral runs whose every digit is zero (also fullwidth or CJK forms)."""

    spans: list[tuple[int, int]] = []
    run_start: int | None = None
    all_zero = True
    for position, character in enumerate([*text, ""]):
        value = unicodedata.numeric(character, None) if character else None
        if value is not None:
            if run_start is None:
                run_start, all_zero = position, True
            all_zero = all_zero and value == 0
            continue
        if run_start is not None and all_zero:
            spans.append((run_start, position))
        run_start = None
    return spans


def denial_cue_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Offsets into ``text`` of every negation, exclusion or zero-quantity cue."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    spans: list[tuple[int, int]] = []
    for tokens in _views(text):
        for token in tokens:
            if token.kind == "cjk":
                # A CJK run has no word spaces: a cue anywhere in it reports the run.
                if any(cue in token.folded for cue in _CJK_CUES):
                    spans.append((token.start, token.end))
            elif _word_denial(token) is not None:
                spans.append((token.start, token.end))
        words = [token for token in tokens if token.kind == "word"]
        for left, right in itertools.pairwise(words):
            if (left.skeleton, right.skeleton) in _CUE_BIGRAMS:
                spans.append((left.start, right.end))
    folded = _fold(text)
    for match in _SLASH_CUE.finditer(folded):
        # Offsets are exact only when folding kept the length; otherwise the whole text
        # is reported, so a cue is never placed inside a span that does not hold it.
        spans.append((match.start(), match.end()) if len(folded) == len(text) else (0, len(text)))
    spans.extend(_zero_numerals(text))
    return tuple(sorted(set(spans)))


def denial_refusal(text: str) -> str | None:
    """``negation_cue`` or ``zero_quantity`` when ``text`` carries a denial cue, else None."""

    if _zero_numerals(text) or any(
        _word_denial(token) == ZERO_QUANTITY
        for tokens in _views(text)
        for token in tokens
        if token.kind == "word"
    ):
        return ZERO_QUANTITY
    return NEGATION_CUE if denial_cue_spans(text) else None


def _control_refusal(text: str) -> bool:
    for character in text:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Co", "Cs", "Cn"} and not character.isspace():
            return True
        if is_default_ignorable(character) or character in _BLANK_SYMBOLS:
            return True
    return False


def _script_refusal(text: str, scripts: frozenset[str]) -> str | None:
    families = letter_script_families(text)
    if len(families) > 1:
        return SCRIPT_MIXED
    if len(families) != 1:
        return SCRIPT_UNSUPPORTED
    script = _FAMILY_SCRIPT.get(next(iter(families)))
    if script is None or script not in scripts:
        return SCRIPT_UNSUPPORTED
    for character in text:
        if not character.isalpha():
            continue
        code = ord(character)
        if script == "latin":
            inside = any(first <= code <= last for first, last in _LATIN_RANGES)
        else:
            inside = _CJK_RANGE[0] <= code <= _CJK_RANGE[1]
        if not inside:
            return SCRIPT_UNSUPPORTED
    return None


def _reference_refusal(text: str) -> str | None:
    if any(character in _INDEX_MARKERS for character in text):
        return IMAGE_REFERENCE
    for token in _tokens(text):
        if token.kind == "cjk":
            if any(character in _CJK_IMAGE for character in token.folded):
                return IMAGE_REFERENCE
            if any(character in _CJK_DEIXIS for character in token.folded):
                return DEIXIS
            continue
        skeleton = token.skeleton
        if skeleton in _IMAGE_NOUNS or token.folded in _VIETNAMESE_IMAGE:
            return IMAGE_REFERENCE
        if any(
            skeleton != noun and (skeleton.startswith(noun) or skeleton.endswith(noun))
            for noun in _GLUED_IMAGE_NOUNS
        ):
            return IMAGE_REFERENCE
        if skeleton in _DEIXIS_WORDS or token.folded in _VIETNAMESE_DEIXIS:
            return DEIXIS
    if any(unicodedata.numeric(character, None) is not None for character in text):
        return NUMERAL
    return None


def _refusal(
    raw_texts: Sequence[str], text: str, *, max_characters: int, scripts: frozenset[str]
) -> str | None:
    for candidate in (*raw_texts, text):
        denial = denial_refusal(candidate)
        if denial is not None:
            return denial
    if any(_control_refusal(candidate) for candidate in (*raw_texts, text)):
        return CONTROL_CHARACTER
    if not text.strip():
        return EMPTY_TEXT
    if unicodedata.normalize("NFKC", text) != text:
        return COMPATIBILITY_FORM
    if len(text) > max_characters:
        return TEXT_TOO_LONG
    script = _script_refusal(text, scripts)
    if script is not None:
        return script
    for candidate in (*raw_texts, text):
        reference = _reference_refusal(candidate)
        if reference is not None:
            return reference
    return None


def keyword_refusal(raw_texts: Sequence[str], query: str, gate: KeywordGate) -> str | None:
    """Why a normalized keyword ``query`` (from the prompt spans ``raw_texts``) is refused.

    ``None`` admits it. A code in ``DENIAL_REFUSALS`` means the text itself carries a
    denial; any other code means the query is unsupported.
    """

    if not isinstance(query, str) or isinstance(raw_texts, str):
        raise TypeError("query must be a string and raw_texts a sequence of strings")
    if not all(isinstance(item, str) for item in raw_texts):
        raise TypeError("raw_texts must hold strings only")
    return _refusal(raw_texts, query, max_characters=gate.max_characters, scripts=gate.scripts)


def generation_subject_refusal(subject: object) -> str | None:
    """Why a roster subject (the ENTITY text the ledger bound) cannot name a reference.

    The subject is letters, marks, spaces, hyphens and apostrophes within the editor
    subject bound and passes every gate rule; the admitted scripts are all listed ones,
    since the configured script set already bounded the keyword query that holds it.
    """

    if not isinstance(subject, str) or not subject.strip():
        return EMPTY_TEXT
    if len(subject) > MAX_REFERENCE_SUBJECT:
        return TEXT_TOO_LONG
    for character in subject:
        if unicodedata.category(character)[0] in {"L", "M"}:
            continue
        if character in _SUBJECT_PUNCTUATION:
            continue
        return SUBJECT_CHARACTER
    normalized = unicodedata.normalize("NFC", subject)
    return _refusal(
        (subject,), normalized, max_characters=MAX_REFERENCE_SUBJECT, scripts=KEYWORD_SCRIPTS
    )


def generation_subject_is_safe(subject: object) -> bool:
    return generation_subject_refusal(subject) is None


__all__ = [
    "COMPATIBILITY_FORM",
    "CONTROL_CHARACTER",
    "DEIXIS",
    "DENIAL_REFUSALS",
    "EMPTY_TEXT",
    "IMAGE_REFERENCE",
    "KEYWORD_SCRIPTS",
    "NEGATION_CUE",
    "NUMERAL",
    "SCRIPT_MIXED",
    "SCRIPT_UNSUPPORTED",
    "SUBJECT_CHARACTER",
    "TEXT_TOO_LONG",
    "ZERO_QUANTITY",
    "KeywordGate",
    "KeywordScript",
    "denial_cue_spans",
    "denial_refusal",
    "generation_subject_is_safe",
    "generation_subject_refusal",
    "keyword_refusal",
]
