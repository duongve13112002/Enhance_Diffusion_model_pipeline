"""R3-ROUTEA-CONTEXT: the sentence a route-A call carries for its keyword (decision 446).

A pure, language-neutral cut. The keyword's span is the planner's own source offsets (the ledger
requirement's ``source.start``/``source.end`` into the prompt text); the sentence is the planner
segment (``prompt_segments.segment_prompt``: terminal punctuation of any script, CJK full stops and
line breaks) that holds the span. No tokenizer, word list or per-language rule is involved. A
segment longer than the profile's limit is narrowed around the keyword, never past a combining
mark, a joiner or a Hangul jamo continuation (so a base letter is never parted from its mark) and,
when the segment is cut, back to a whitespace edge where one exists.

Fail-closed invariant (an allowlist): a context is produced only when the source text hashes to
the digest the keyword set recorded for that source, the span is a non-empty range inside the text
and inside exactly one planner segment, and the cut text contains the whole span in at most
``limit`` characters. Every other input returns a closed failure code and no text. The text is
always ``raw[start:end]``, so a verifier recomputes it from the prompt and the recorded offsets and
compares ``sha256``.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from image_correction.prompt_segments import PromptSegment, PromptSegmentationError, segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

# Protocol-bound closed reason codes of a missing sentence (the record stores them).
NO_OFFSETS: Final = "no_offsets"
NO_SOURCE_TEXT: Final = "no_source_text"
SOURCE_HASH_MISMATCH: Final = "source_hash_mismatch"
SEGMENTATION_FAILED: Final = "segmentation_failed"
SPAN_NOT_IN_SEGMENT: Final = "span_not_in_segment"
SPAN_EXCEEDS_LIMIT: Final = "span_exceeds_limit"
FAILURE_CODES: Final = (
    NO_OFFSETS,
    NO_SOURCE_TEXT,
    SOURCE_HASH_MISMATCH,
    SEGMENTATION_FAILED,
    SPAN_NOT_IN_SEGMENT,
    SPAN_EXCEEDS_LIMIT,
)
# Protocol-bound Unicode continuation set: joiners and the conjoining Hangul vowel/final jamo
# (categories M* are tested by category).
_JOINERS: Final = frozenset("‌‍")
_HANGUL_CONTINUATION: Final = ((0x1160, 0x11FF), (0xD7B0, 0xD7FF))


@dataclass(frozen=True, slots=True)
class KeywordContext:
    """The cut sentence: ``text == raw[start:end]`` of the source named by the caller, around the
    keyword span ``raw[span_start:span_end]`` it was cut for."""

    text: str
    start: int
    end: int
    span_start: int
    span_end: int

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ContextFailure:
    """A closed ``FAILURE_CODES`` member: no sentence is available."""

    code: str


def is_continuation(character: str) -> bool:
    """Whether ``character`` must stay with the character before it (never starts a cut)."""

    if unicodedata.category(character).startswith("M") or character in _JOINERS:
        return True
    code = ord(character)
    return any(low <= code <= high for low, high in _HANGUL_CONTINUATION)


def cut_context(
    raw: str,
    segments: Sequence[PromptSegment],
    span: tuple[int, int] | None,
    limit: int,
) -> KeywordContext | ContextFailure:
    """The sentence of ``span`` inside ``raw`` (see the module doc); never raises."""

    if span is None:
        return ContextFailure(NO_OFFSETS)
    start, end = span
    if type(limit) is not int or limit < 1:
        return ContextFailure(SPAN_EXCEEDS_LIMIT)
    if not 0 <= start < end <= len(raw):
        return ContextFailure(SPAN_NOT_IN_SEGMENT)
    holders = [item for item in segments if item.start <= start and end <= item.end]
    if len(holders) != 1 or not 0 <= holders[0].start < holders[0].end <= len(raw):
        return ContextFailure(SPAN_NOT_IN_SEGMENT)
    segment = holders[0]
    if segment.end - segment.start <= limit:
        return KeywordContext(
            raw[segment.start : segment.end], segment.start, segment.end, start, end
        )
    slack = limit - (end - start)
    if slack < 0:
        return ContextFailure(SPAN_EXCEEDS_LIMIT)
    room_left, room_right = start - segment.start, segment.end - end
    left = min(room_left, slack // 2)
    right = min(room_right, slack - left)
    # What the right side cannot use goes to the left, so the window is as wide as the limit allows.
    left = min(room_left, slack - right)
    low = start - left
    if low > segment.start:
        low = _snap_start(raw, low, start)
    # What the left snap gave up goes to the right edge, which then snaps in its turn: the window
    # loses at most one partial word (and a space) of the limit, never the whole side.
    high = end + min(room_right, slack - (start - low))
    if high < segment.end:
        high = _snap_end(raw, high, end)
    return KeywordContext(raw[low:high], low, high, start, end)


def _snap_start(raw: str, low: int, start: int) -> int:
    """A left edge ``low`` that fell inside a word moves to the first word start after it (the
    whitespace farthest from the keyword, so the window keeps its width); with no whitespace in
    ``[low, start)`` the cut stays a character cut."""

    if not raw[low - 1].isspace():
        for index in range(low, start):
            if raw[index].isspace():
                low = index + 1
                break
    # Never start on whitespace or on a mark whose base was cut away.
    while low < start and (raw[low].isspace() or is_continuation(raw[low])):
        low += 1
    return low


def _snap_end(raw: str, high: int, end: int) -> int:
    """The mirror image: a right edge inside a word moves back to the last word end after the
    keyword (the whitespace farthest from it); never splits a character from its marks."""

    if not raw[high].isspace():
        for index in range(high - 1, end - 1, -1):
            if raw[index].isspace():
                high = index
                break
    while high > end and (raw[high - 1].isspace() or is_continuation(raw[high])):
        high -= 1
    return high


def segments_of(
    raw: str | None, expected_sha256: str | None
) -> tuple[PromptSegment, ...] | ContextFailure:
    """The planner segments of a source text, only when its digest is the recorded one."""

    if not raw:
        return ContextFailure(NO_SOURCE_TEXT)
    if expected_sha256 is None:
        return ContextFailure(SOURCE_HASH_MISMATCH)
    try:
        # The envelope every generation stage builds: a generation prompt is always declared
        # natural language, and its digest does not depend on the id (generation_planning).
        envelope = build_prompt_envelope(
            prompt_id="route-a-context",
            role=PromptRole.ORIGINAL,
            raw_content=raw,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
        if envelope.sha256 != expected_sha256:
            return ContextFailure(SOURCE_HASH_MISMATCH)
        return segment_prompt(envelope)
    except (PromptSegmentationError, ValueError):
        return ContextFailure(SEGMENTATION_FAILED)


def recompute_context(
    raw_by_source: Mapping[str, str],
    source: str,
    start: int,
    end: int,
    limit: int,
    expected_sha256: str | None,
) -> KeywordContext | ContextFailure:
    """What a verifier recomputes for a recorded ``(source, start, end)``: the cut of the prompt."""

    raw = raw_by_source.get(source, "")
    segments = segments_of(raw, expected_sha256)
    if isinstance(segments, ContextFailure):
        return segments
    return cut_context(raw, segments, (start, end), limit)


__all__ = [
    "FAILURE_CODES",
    "NO_OFFSETS",
    "NO_SOURCE_TEXT",
    "SEGMENTATION_FAILED",
    "SOURCE_HASH_MISMATCH",
    "SPAN_EXCEEDS_LIMIT",
    "SPAN_NOT_IN_SEGMENT",
    "ContextFailure",
    "KeywordContext",
    "cut_context",
    "is_continuation",
    "recompute_context",
    "segments_of",
]
