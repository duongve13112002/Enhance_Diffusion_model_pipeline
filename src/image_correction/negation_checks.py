"""Negation checks for added candidates (R3-CONCEPT-RETRIEVAL levers (a1) and (a2)).

Fail-closed allowlist invariant (decisions 130, 385): a candidate that only an added
channel supports (``flagged_only``, ``whole_only``, ``restored_only``) is accept-eligible
only when its check is ``passed``. ``passed`` needs positive evidence on the bytes of the
normalised prompt: every cue token is excluded by the plan or cleared by an explicit
listed form, and none of the closed fail lists matches. ``failed`` and ``not_run`` both go
to review; a real negation of the original prompt is always refused.

Cue tokens (``_cue_tokens``) are the gate cues (``generation_keyword_gate.denial_cues``)
plus the forms the gate does not list:

- an unmarked word whose skeleton is that of a marked Vietnamese table cue or of an
  ASCII slang negator ("cho", "cam", "tranh", "hk"): a prompt with one marked word does not
  prove the other words were typed with marks (pre-mortem RC2);
- marked slang negators ("hổng", "đéo");
- telex and VNI typings of a marked cue, generated from the cue table ("khoong",
  "kho6ng"), and an unmarked word whose doubled letters collapse to a cue skeleton;
- replacement and exceptive markers ("thay vì", "hơn là", "in place of", "replace");
- privative closed compounds ("hatless", "sugarfree");
- removal and exclusion forms ("hủy", "từ chối", "loại bỏ", "barring", "wo"), a leading
  dash ("-hat", the negative-prompt token), and a mistoned "khong" that is no real word;
- edit markers whose second part follows the first later in the prompt ("change a hat to",
  "thay áo bằng", "chuyển áo sang"), across any punctuation;
- glued typings: a gate-cue or table skeleton of four or more letters inside a word that is
  no Vietnamese syllable ("photaikhonghanh", "exceptadog"). It also refuses real words that
  hold such a skeleton ("vietnamien" holds "mien", "blessing" holds "less"): over-refusal is
  the fail-closed side.

The lists are closed, so a negator nobody listed still passes (residual fail-open, stated
in the docs); the entailment check (d) and the sealed false-pass count are the second
layer. The checks never prove the absence of negation. A longer fail list only adds
refusals, but ``POSITIVE_READINGS`` is the opposite kind: every key admits candidates, so
widening it needs a review.

- (a1) ``structural_check``, for ``whole_only``: ``passed`` only for a plan with no
  refusal, no exclusion, no rule-6 span, no flagged window and no cue token, except a
  gate cue inside a listed marked non-cue pair ("không gian", "bún chả") when the cue is
  the pair's first word or no word follows the pair ("bún chả Hà Nội" stays refused: a cue
  that is the pair's second word may negate what follows).
- (a2) ``restored_check``, for ``flagged_only`` and ``restored_only`` (prompt level; PM,
  2026-10-16): ``not_run`` unless the restoration is ``restored`` and passes integrity
  again; ``failed`` when a cue token of the original is not cleared by an allowlisted
  positive reading (``POSITIVE_READINGS``; never for ``NEVER_CLEARED``) or a listed pair
  of the restored text; ``not_run`` when the restorer left such a word unmarked; otherwise
  (a1) on the restored plan decides.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterator
from typing import Final, Literal

from image_correction.auto_reference_negation import vietnamese_syllable
from image_correction.concept_mentions import (
    VIETNAMESE_MARKED_CUES,
    MentionPlan,
    non_cue_pair_spans,
    trigram_fold,
    unaccented_prompt,
    word_spans,
)
from image_correction.diacritics_restoration import RESTORATION_STATUSES, restoration_integrity
from image_correction.generation_keyword_gate import cue_skeletons, denial_cues, skeleton_text

StructuralCheck = Literal["passed", "failed"]
# The ``concept_decision.NegationCheck`` states a check can report.
RestoredCheck = Literal["passed", "failed", "not_run"]
CueKind = Literal[
    "gate", "unmarked", "slang", "typed", "replacement", "privative", "removal", "glued"
]


def _nfc(*words: str) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", word) for word in words)


# Safety-bound (closed fail list, PM answer 1): marked Vietnamese slang and abbreviated
# negators the gate does not list, matched on the case-folded NFC word.
_MARKED_SLANG: Final = _nfc("hổng", "hông", "đéo", "kô", "khôg", "hơm")
# Safety-bound (closed fail list): unmarked slang and abbreviated negators, as skeletons.
_UNMARKED_SLANG: Final = frozenset(
    {"ko", "hok", "hong", "hem", "hk", "kh", "khg", "khog", "k", "kg", "deo", "khum"}
)
# Safety-bound (review F2): unmarked removal verbs that are no common content word. "ngung"
# is "ngừng" and "ngưng" (stop); "huy", "dep", "bot" and the like are names, "đẹp" and "bột".
_UNMARKED_REMOVAL: Final = frozenset({"ngung"})
# Safety-bound: unmarked skeletons read as possible negators (every marked table cue and
# every listed slang form, unmarked, and the unmarked removal verbs).
_UNMARKED_CUES: Final = (
    frozenset(trigram_fold(cue) for cue in VIETNAMESE_MARKED_CUES | _MARKED_SLANG)
    | _UNMARKED_SLANG
    | _UNMARKED_REMOVAL
)
# Safety-bound (PM answer 1, decision 393): skeletons neither a restorer reading nor a listed
# pair of the restored text ever clears. "chua", "cho", "tranh" and "cha" stay refused while
# they may be negators.
NEVER_CLEARED: Final = frozenset(
    {"khong", "ko", "hok", "chang", "dung", "cho", "chua", "no", "not", "non", "without"}
    | {"hem", "hk", "kh", "khg", "khog", "k", "kg", "khum", "ban", "nor", "never"}
    | {"tranh", "cha"}
)
# Safety-bound (Vietnamese orthography, PM answer 1): the only restorer readings that
# clear a cue skeleton; each is a marked word with no negating sense. A skeleton that is
# not a key is never cleared by a reading (a listed pair of the restored text may clear a
# skeleton outside ``NEVER_CLEARED``). Widening it admits candidates, so it needs a review.
POSITIVE_READINGS: Final[dict[str, frozenset[str]]] = {
    "bo": _nfc("bò", "bộ", "bơ", "bờ", "bó", "bổ", "bọ", "bố", "bồ", "bô", "bở"),
    "thieu": _nfc("thiều", "thiêu"),
    "vang": _nfc("vàng", "váng"),
    "tru": _nfc("trụ", "trú", "trù", "trữ"),
    "mien": _nfc("miền", "miến"),
    "xoa": _nfc("xõa", "xòa"),
    "cam": _nfc("cảm", "cầm", "cắm", "cám"),
    "khoi": _nfc("khói", "khối", "khơi", "khởi", "khôi"),
    "hong": _nfc("hồng"),
    "deo": _nfc("đeo", "dẻo", "đèo"),
}
# Safety-bound (closed fail list, PM answer 3): replacement and exceptive markers, as word
# sequences of the trigram fold; a tuple of two parts matches the first part followed
# later in the same clause by the second ("thay áo bằng váy").
_REPLACEMENT_RUNS: Final = (
    ("thay", "vi"),
    ("thay", "the"),
    ("hon", "la"),
    ("rather", "than"),
    ("instead",),
    ("in", "place", "of"),
    ("in", "lieu", "of"),
    ("kieng",),
    ("replace",),
    ("replaces",),
    ("replaced",),
    ("replacing",),
    ("replacement",),
    ("swap",),
    ("swaps",),
    ("swapped",),
    ("swapping",),
    ("substitute",),
    ("substituted",),
    ("substituting",),
    ("swop",),
    ("swops",),
    ("swopped",),
    ("swopping",),
)


def _inflected(verbs: str, particles: str) -> tuple[tuple[str, str], ...]:
    return tuple((verb, particle) for verb in verbs.split() for particle in particles.split())


# Safety-bound (decision 393, review F2): edit and replacement markers whose second part
# follows the first later in the prompt ("thay áo bằng váy", "change a hat to a cap"). The
# gap crosses any punctuation: "thay hành, bằng bún" is one marker. Source: the verbs and
# particles of the reproduced leaks (review F2) with their inflections.
_REPLACEMENT_GAPPED: Final = (
    ("thay", "bang"),
    ("thay", "thanh"),
    ("doi", "thanh"),
    ("doi", "sang"),
    ("chuyen", "sang"),
    ("chuyen", "thanh"),
    *_inflected("change changes changed changing", "to into"),
    *_inflected("turn turns turned turning", "to into"),
    *_inflected("switch switches switched switching", "to into"),
    *_inflected("exchange exchanges exchanged exchanging", "to into for"),
)
# Safety-bound (review F2): removal and exclusion word runs of the trigram fold. Sources:
# the Vietnamese dictionary entries "từ chối" (refuse), "loại bỏ" (eliminate) and "loại trừ"
# (exclude), and the English chat spelling "with out" (not checked against a dictionary).
_REMOVAL_RUNS: Final = (("tu", "choi"), ("loai", "bo"), ("loai", "tru"), ("with", "out"))
# Safety-bound (review F2): marked Vietnamese removal verbs the gate does not list: "hủy" and
# "huỷ" (cancel), "dẹp" (clear away), "bớt" (reduce), "ngừng" and "ngưng" (stop). Their
# unmarked spellings are common content words ("huy", "dep", "bot") except "ngung".
# Also the content-sense words whose fit-row cost was measured small (batch 6 part A fix 1: no
# gold candidate lost, at most one query changed per word): "hết" (run out), "mất" (lost),
# "tắt" (switch off), "thôi" (stop), "dừng" (stop), "ngăn" (block), "gạt" (brush aside). Left
# out for their cost or content sense: "loại" alone (9 queries, 4 admissions: "kind of"),
# "cắt" (3 queries: "cắt tóc"), "dùng" (use) and every unmarked spelling ("cat", "mat",
# "thoi" lost a gold candidate). Unmarked "dung" is already refused as the skeleton of "đừng".
_MARKED_REMOVAL: Final = _nfc(
    "hủy", "huỷ", "dẹp", "bớt", "ngừng", "ngưng", "hết", "mất", "tắt", "thôi", "dừng", "ngăn", "gạt"
)
# Safety-bound (review F2): English removal and exclusion words the gate does not list, as
# skeletons: "wo" and "wthout" (chat spellings of "without"), "barring" (preposition), and
# the informal "nope" and "nah". Sources are the review's reproduced inputs; dictionary entries
# for "barring", "nope" and "nah" were not fetched.
_ENGLISH_REMOVAL: Final = frozenset({"wo", "wthout", "barring", "nope", "nah"})
# Safety-bound (review F2): a Vietnamese word whose skeleton is "khong" and that is a real
# word, not a mistoned "không" ("khổng" Confucius or giant, "khống" fabricated; Hoàng Phê,
# Từ điển tiếng Việt, not fetched). "không" itself is a gate cue.
_REAL_KHONG: Final = _nfc("không", "khổng", "khống")
# Safety-bound (review F2): a negative-prompt token is a word led by a dash that no
# alphanumeric precedes ("-hat", "--hat"); the dashes are the hyphen-minus, U+2010..U+2015,
# the minus sign, the small and fullwidth hyphen-minus.
_DASHES: Final = "".join(map(chr, (0x2D, *range(0x2010, 0x2016), 0x2212, 0xFE63, 0xFF0D)))
_NEGATIVE_TOKEN: Final = re.compile(rf"(?<![^\W_])[{re.escape(_DASHES)}]+(?=[^\W\d_])")
# Safety-bound: privative suffixes of a closed compound word ("hatless", "sugarfree").
_PRIVATIVE_SUFFIXES: Final = ("less", "free")
# Safety-bound (review F2; generated in batch 6 part B, review G1): the skeletons of four or
# more letters scanned inside a glued word ("photaikhonghanh", "exceptadog"): every gate
# cue skeleton (``cue_skeletons``), the table cues and slang, the replacement and removal
# runs joined ("thayvi", "instead", "loaibo") and the English removal words. The marked
# removal verbs stay out: their skeletons are content syllables ("thoi" of "thời trang").
# A word that is one Vietnamese syllable is no glued word ("chuan" holds "chua"); a real
# word holding a skeleton is refused ("blessing" holds "less"), the fail-closed side.
_GLUED_SKELETONS: Final = frozenset(
    skeleton
    for skeleton in (
        *cue_skeletons(),
        *(trigram_fold(cue) for cue in VIETNAMESE_MARKED_CUES | _MARKED_SLANG),
        *_UNMARKED_SLANG,
        *("".join(run) for run in (*_REPLACEMENT_RUNS, *_REMOVAL_RUNS)),
        *_ENGLISH_REMOVAL,
    )
    if len(skeleton) >= 4
)
# Protocol-bound (Vietnamese telex and VNI input methods): the keys typed for a quality
# mark (circumflex, breve, horn, stroke) and for each tone mark.
_TELEX_QUALITY: Final = {
    "â": "aa",
    "ê": "ee",
    "ô": "oo",
    "ă": "aw",
    "ơ": "ow",
    "ư": "uw",
    "đ": "dd",
}
_VNI_QUALITY: Final = {"â": "a6", "ê": "e6", "ô": "o6", "ă": "a8", "ơ": "o7", "ư": "u7", "đ": "d9"}
# The combining tone marks (NFD): acute, grave, hook above, tilde and dot below.
_TONE_MARKS: Final = tuple(map(chr, (0x301, 0x300, 0x309, 0x303, 0x323)))
_TELEX_TONES: Final = dict(zip(_TONE_MARKS, "sfrxj", strict=True))
_VNI_TONES: Final = dict(zip(_TONE_MARKS, "12345", strict=True))


def _letters(word: str) -> tuple[list[str], str | None, int | None]:
    """The toneless letters of a marked word, its tone mark and the toned letter index."""

    letters: list[str] = []
    tone: str | None = None
    toned: int | None = None
    for character in unicodedata.normalize("NFC", word.casefold()):
        parts = unicodedata.normalize("NFD", character)
        marks = [mark for mark in parts[1:] if mark in _TELEX_TONES]
        if marks:
            tone, toned = marks[0], len(letters)
        kept = parts[0] + "".join(mark for mark in parts[1:] if mark not in _TELEX_TONES)
        letters.append(unicodedata.normalize("NFC", kept))
    return letters, tone, toned


def _typings(word: str) -> Iterator[str]:
    """Every telex and VNI typing of ``word``: each quality letter typed or left bare, the
    tone key absent, after the toned letter or at the end."""

    letters, tone, toned = _letters(word)
    for quality, tones in ((_TELEX_QUALITY, _TELEX_TONES), (_VNI_QUALITY, _VNI_TONES)):
        options = [
            (trigram_fold(letter), quality[letter]) if letter in quality else (letter,)
            for letter in letters
        ]
        for chosen in itertools.product(*options):
            yield "".join(chosen)
            if tone is None or toned is None:
                continue
            key = tones[tone]
            yield "".join(chosen) + key
            yield "".join(chosen[: toned + 1]) + key + "".join(chosen[toned + 1 :])


TYPED_CUE_FORMS: Final = frozenset(
    typed
    for cue in VIETNAMESE_MARKED_CUES | _MARKED_SLANG
    for typed in _typings(cue)
    if typed.isascii() and typed != trigram_fold(cue)
)


def _skeleton(word: str) -> str:
    # The gate's skeleton splits digits from letters ("kho6ng"); one word stays one token.
    return skeleton_text(word).replace(" ", "")


def _collapsed(word: str) -> str:
    return "".join(letter for letter, _ in itertools.groupby(word))


def _phrases(text: str, words: tuple[tuple[int, int], ...]) -> Iterator[tuple[int, int, CueKind]]:
    """The replacement markers and removal runs of ``text``; a gapped marker pairs its first
    part with the next occurrence of its second part anywhere later in the prompt."""

    folded = [trigram_fold(text[start:end]) for start, end in words]
    tables: tuple[tuple[tuple[tuple[str, ...], ...], CueKind], ...] = (
        (_REPLACEMENT_RUNS, "replacement"),
        (_REMOVAL_RUNS, "removal"),
    )
    for index in range(len(words)):
        for runs, kind in tables:
            for run in runs:
                if tuple(folded[index : index + len(run)]) == run:
                    yield words[index][0], words[index + len(run) - 1][1], kind
        for first, second in _REPLACEMENT_GAPPED:
            if folded[index] != first:
                continue
            for later in range(index + 1, len(words)):
                if folded[later] == second:
                    yield words[index][0], words[later][1], "replacement"
                    break


def _cue_tokens(text: str) -> list[tuple[int, int, CueKind]]:
    """Every cue token of ``text``: the gate cues and the closed fail lists above."""

    tokens: list[tuple[int, int, CueKind]] = [
        (start, end, "gate") for start, end, _ in denial_cues(text)
    ]
    words = word_spans(text)
    for start, end in words:
        word = text[start:end]
        skeleton = _skeleton(word)
        nfc = unicodedata.normalize("NFC", word.casefold())
        if nfc in _MARKED_SLANG:
            tokens.append((start, end, "slang"))
        elif skeleton in TYPED_CUE_FORMS or (
            skeleton.isascii()
            and skeleton != _collapsed(skeleton)
            and _collapsed(skeleton) in _UNMARKED_CUES
        ):
            tokens.append((start, end, "typed"))
        elif unaccented_prompt(word) and skeleton in _UNMARKED_CUES:
            tokens.append((start, end, "unmarked"))
        elif skeleton.endswith(_PRIVATIVE_SUFFIXES) and len(skeleton) > 4:
            tokens.append((start, end, "privative"))
        elif nfc in _MARKED_REMOVAL or skeleton in _ENGLISH_REMOVAL:
            tokens.append((start, end, "removal"))
        elif skeleton == "khong" and nfc not in _REAL_KHONG:
            # A mistoned "không" ("khỏng", "khóng"): no real word, so a typing of the cue.
            tokens.append((start, end, "typed"))
        elif _glued(word, skeleton):
            tokens.append((start, end, "glued"))
    tokens.extend((start, end, kind) for start, end, kind in _phrases(text, words))
    tokens.extend((m.start(), m.end(), "removal") for m in _NEGATIVE_TOKEN.finditer(text))
    return tokens


def _glued(word: str, skeleton: str) -> bool:
    """Whether ``word`` is no Vietnamese syllable and holds a scanned cue skeleton inside."""

    return not vietnamese_syllable(word) and any(
        cue in skeleton and cue != skeleton for cue in _GLUED_SKELETONS
    )


def _cleared_by_pair(text: str, start: int, end: int, pairs: tuple[tuple[int, int], ...]) -> bool:
    """Whether a listed non-cue pair clears the gate cue at ``start:end``: the cue opens the
    pair, or no word follows it. A pair that ends in a cue ("chân không") followed by a word
    may read "chân | không có hành", so it clears nothing there (review F3; the over-refusal of
    "hàng không Việt Nam" is accepted)."""

    return any(
        low <= start
        and end <= high
        and (start == low or not any(first >= high for first, _ in word_spans(text)))
        for low, high in pairs
    )


def structural_check(plan: MentionPlan) -> StructuralCheck:
    """(a1): ``passed`` only for a plan with no refusal, no exclusion, no rule-6 span, no
    window marked unverifiable or ambiguous, and no cue token other than a gate cue inside
    a listed marked non-cue pair; anything else is ``failed``."""

    if not isinstance(plan, MentionPlan):
        raise TypeError("plan must be a MentionPlan")
    if (
        plan.refusal is not None
        or plan.excluded
        or plan.ambiguous
        or plan.ambiguous_windows
        or not plan.windows
        or any(w.negation_unverifiable or w.negation_ambiguous for w in plan.windows)
    ):
        return "failed"
    text = plan.query.text
    pairs = non_cue_pair_spans(text)
    # A cue the planner lifted (rules D1/D2, hyphen compounds) is unresolved unless listed.
    if any(
        kind != "gate" or not _cleared_by_pair(text, start, end, pairs)
        for start, end, kind in _cue_tokens(text)
    ):
        return "failed"
    return "passed"


def restored_check(
    original: MentionPlan, status: str | None, restored: MentionPlan | None
) -> RestoredCheck:
    """(a2) for one prompt: ``status`` is the restoration status (None: no row), and
    ``restored`` the plan of the restored text under the original's settings."""

    if not isinstance(original, MentionPlan):
        raise TypeError("original must be a MentionPlan")
    if status is not None and status not in RESTORATION_STATUSES:
        raise ValueError(f"unknown restoration status {status!r}")
    if status != "restored" or restored is None:
        return "not_run"
    if not isinstance(restored, MentionPlan):
        raise TypeError("restored must be a MentionPlan")
    text, restored_text = original.query.text, restored.query.text
    if not restoration_integrity(text, restored_text):
        return "not_run"
    pairs = non_cue_pair_spans(restored_text)
    unresolved = False
    for start, end, kind in _cue_tokens(text):
        if kind not in ("gate", "unmarked") or len(word_spans(text[start:end])) != 1:
            return "failed"
        skeleton = _skeleton(text[start:end])
        reading = unicodedata.normalize("NFC", restored_text[start:end].casefold())
        if skeleton in NEVER_CLEARED:
            return "failed"
        if reading in POSITIVE_READINGS.get(skeleton, frozenset()) or _cleared_by_pair(
            restored_text, start, end, pairs
        ):
            continue
        if reading == unicodedata.normalize("NFC", text[start:end].casefold()):
            unresolved = True
            continue
        return "failed"
    if unresolved:
        return "not_run"
    return structural_check(restored)


__all__ = [
    "NEVER_CLEARED",
    "POSITIVE_READINGS",
    "TYPED_CUE_FORMS",
    "RestoredCheck",
    "StructuralCheck",
    "restored_check",
    "structural_check",
]
