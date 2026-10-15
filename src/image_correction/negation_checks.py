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
- privative closed compounds ("hatless", "sugarfree").

The lists are closed, so a negator nobody listed still passes (residual fail-open, stated
in the docs); the entailment check (d) and the sealed false-pass count are the second
layer. The checks never prove the absence of negation.

- (a1) ``structural_check``, for ``whole_only``: ``passed`` only for a plan with no
  refusal, no exclusion, no rule-6 span, no flagged window and no cue token, except a
  gate cue inside a listed marked non-cue pair ("không gian", "bún chả").
- (a2) ``restored_check``, for ``flagged_only`` and ``restored_only`` (prompt level; PM,
  2026-10-16): ``not_run`` unless the restoration is ``restored`` and passes integrity
  again; ``failed`` when a cue token of the original is not cleared by an allowlisted
  positive reading (``POSITIVE_READINGS``; never for ``NEVER_CLEARED``) or a listed pair
  of the restored text; ``not_run`` when the restorer left such a word unmarked; otherwise
  (a1) on the restored plan decides.
"""

from __future__ import annotations

import itertools
import unicodedata
from collections.abc import Iterator
from typing import Final, Literal

from image_correction.concept_mentions import (
    VIETNAMESE_MARKED_CUES,
    MentionPlan,
    non_cue_pair_spans,
    trigram_fold,
    unaccented_prompt,
    word_spans,
)
from image_correction.diacritics_restoration import RESTORATION_STATUSES, restoration_integrity
from image_correction.generation_keyword_gate import denial_cues, skeleton_text

StructuralCheck = Literal["passed", "failed"]
# The ``concept_decision.NegationCheck`` states a check can report.
RestoredCheck = Literal["passed", "failed", "not_run"]
CueKind = Literal["gate", "unmarked", "slang", "typed", "replacement", "privative"]


def _nfc(*words: str) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", word) for word in words)


# Safety-bound (closed fail list, PM answer 1): marked Vietnamese slang and abbreviated
# negators the gate does not list, matched on the case-folded NFC word.
_MARKED_SLANG: Final = _nfc("hổng", "hông", "đéo", "kô", "khôg", "hơm")
# Safety-bound (closed fail list): unmarked slang and abbreviated negators, as skeletons.
_UNMARKED_SLANG: Final = frozenset(
    {"ko", "hok", "hong", "hem", "hk", "kh", "khg", "khog", "k", "kg", "deo", "khum"}
)
# Safety-bound: unmarked skeletons read as possible negators (every marked table cue and
# every listed slang form, unmarked).
_UNMARKED_CUES: Final = (
    frozenset(trigram_fold(cue) for cue in VIETNAMESE_MARKED_CUES | _MARKED_SLANG) | _UNMARKED_SLANG
)
# Safety-bound (PM answer 1): skeletons a restorer reading never clears.
NEVER_CLEARED: Final = frozenset(
    {"khong", "ko", "hok", "chang", "dung", "cho", "chua", "no", "not", "non", "without"}
    | {"hem", "hk", "kh", "khg", "khog", "k", "kg", "khum", "ban", "nor", "never"}
)
# Safety-bound (Vietnamese orthography, PM answer 1): the only restorer readings that
# clear a cue skeleton; each is a marked word with no negating sense. A skeleton that is
# not a key is never cleared by a reading (a listed pair of the restored text may clear a
# skeleton outside ``NEVER_CLEARED``).
POSITIVE_READINGS: Final[dict[str, frozenset[str]]] = {
    "bo": _nfc("bò", "bộ", "bơ", "bờ", "bó", "bổ", "bọ", "bố", "bồ", "bô", "bở"),
    "cha": _nfc("chà", "chá"),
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
)
_REPLACEMENT_GAPPED: Final = (("thay", "bang"), ("doi", "thanh"), ("doi", "sang"))
# Safety-bound: privative suffixes of a closed compound word ("hatless", "sugarfree").
_PRIVATIVE_SUFFIXES: Final = ("less", "free")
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
_CLAUSE_ENDS: Final = frozenset(",;.!?:()[]{}\n")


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


def _replacements(text: str, words: tuple[tuple[int, int], ...]) -> Iterator[tuple[int, int]]:
    folded = [trigram_fold(text[start:end]) for start, end in words]
    for index in range(len(words)):
        for run in _REPLACEMENT_RUNS:
            if tuple(folded[index : index + len(run)]) == run:
                yield words[index][0], words[index + len(run) - 1][1]
        for first, second in _REPLACEMENT_GAPPED:
            if folded[index] != first:
                continue
            for later in range(index + 1, len(words)):
                if any(c in _CLAUSE_ENDS for c in text[words[later - 1][1] : words[later][0]]):
                    break
                if folded[later] == second:
                    yield words[index][0], words[later][1]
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
        if unicodedata.normalize("NFC", word.casefold()) in _MARKED_SLANG:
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
    tokens.extend((start, end, "replacement") for start, end in _replacements(text, words))
    return tokens


def _inside(start: int, end: int, spans: tuple[tuple[int, int], ...]) -> bool:
    return any(low <= start and end <= high for low, high in spans)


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
        kind != "gate" or not _inside(start, end, pairs) for start, end, kind in _cue_tokens(text)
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
        if reading in POSITIVE_READINGS.get(skeleton, frozenset()) or _inside(start, end, pairs):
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
