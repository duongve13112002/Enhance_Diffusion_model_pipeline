"""R3-MERGED-VLM: does a model-written prompt carry the text a retrieved concept showed the model?

R-261 allows no reference text in a generator prompt. The check compares against exactly what the
merged call showed (the concept's name, id and description as bounded by
``merged_vlm.description_max_characters``) and works the same for every script:

* text is folded with NFKC and case folding, then reduced to its letters, digits and combining
  marks by Unicode general category (``L*``, ``N*``, ``M*``). Punctuation, symbols, separators,
  controls and invisible format characters are dropped, so spacing, punctuation, width and
  normalization-form variants of a copy compare equal. There is no word model and no per-language
  rule, so scripts written without spaces need nothing special;
* a second description comparison decomposes with NFKD, drops nonzero canonical combining
  classes, casefolds and recomposes with NFC before the same category filter. Each comparison
  measures UTF-8 bytes in its own folded text and uses exemptions folded the same way. A match
  in either comparison is a leak, so the accent fold cannot remove an existing refusal;
* a copy is a span of the shown description of at least ``min_span_bytes`` UTF-8 bytes that the
  prompt carries and neither the user's own prompt nor the concept's name contains. UTF-8 length
  is the script-neutral density proxy: a clause is about 24 bytes of Latin, Vietnamese or Greek
  letters and about 8 Chinese, Japanese or Thai characters;
* a concept id is an ASCII key (``merged_vlm_contract``); one with an underscore, digit, dot or
  dash is matched as a token between non-alphanumeric ASCII characters, so a neighbouring CJK or
  Thai letter does not hide it. An all-letter id is an ordinary word and cannot be told from prose.

The span length is a profile value (``merged_vlm.reference_leak_min_span_bytes``).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Final

from image_correction.merged_vlm_contract import RetrievedConcept

# Safety-bound closed reason: a model-written prompt carries reference text (R-261, zero leaks).
REFERENCE_TEXT_LEAK: Final = "merged_reference_text_leak"
# Safety-bound: the general categories that carry meaning (letters, numbers, combining marks).
_KEPT_CATEGORIES = frozenset({"L", "N", "M"})


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())


def letters_only(text: str) -> str:
    """The text as letters, digits and combining marks of the folded form, nothing else."""

    folded = _normalized(text)
    while True:
        kept = "".join(char for char in folded if unicodedata.category(char)[0] in _KEPT_CATEGORIES)
        # Dropping a character can let a base letter and its combining mark compose, so the
        # kept text is normalized again until nothing changes (the result is then idempotent).
        again = _normalized(kept)
        if again == folded:
            return folded
        folded = again


def _accentless_letters(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    unmarked = "".join(char for char in decomposed if not unicodedata.combining(char))
    return letters_only(unicodedata.normalize("NFC", unmarked.casefold()))


def _spaced(text: str) -> str:
    return " ".join(_normalized(text).split())


def _utf8_length(char: str) -> int:
    return len(char.encode("utf-8", "replace"))


def minimal_spans(text: str, min_span_bytes: int) -> frozenset[str]:
    """The shortest span starting at each position that is at least ``min_span_bytes`` long.

    Every longer span of ``text`` contains the minimal span at its first position, so testing these
    finds a copy of any span of the required length.
    """

    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + _utf8_length(char))
    spans: set[str] = set()
    end = 0
    for start in range(len(text)):
        while end < len(offsets) and offsets[end] - offsets[start] < min_span_bytes:
            end += 1
        if end >= len(offsets):
            break
        spans.add(text[start:end])
    return frozenset(spans)


def _id_carried(concept_id: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(concept_id)}(?![a-z0-9])", text) is not None


def _matches(
    prompt: str,
    original: str,
    shown: Iterable[RetrievedConcept],
    image_texts: Iterable[str],
    min_span_bytes: int,
) -> Iterator[tuple[Callable[[str], str], str]]:
    """Yield each matched span together with the comparison that located it."""
    if type(min_span_bytes) is not int or min_span_bytes < 1:
        raise ValueError("min_span_bytes must be a positive integer")
    prompt_letters = letters_only(prompt)
    original_letters = letters_only(original)
    prompt_spaced = _spaced(prompt)
    original_spaced = _spaced(original)
    folded_prompt = _accentless_letters(prompt)
    folded_original = _accentless_letters(original)
    for concept in shown:
        concept_id = _spaced(concept.concept_id)
        # An all-letter id is prose; every other id is an internal key.
        if (
            not concept_id.isalpha()
            and _id_carried(concept_id, prompt_spaced)
            and not _id_carried(concept_id, original_spaced)
        ):
            yield _spaced, concept_id
        name_letters = letters_only(concept.name)
        for span in minimal_spans(letters_only(concept.description), min_span_bytes):
            if span in prompt_letters and span not in original_letters and span not in name_letters:
                yield letters_only, span
        folded_name = _accentless_letters(concept.name)
        folded_description = _accentless_letters(concept.description)
        for span in minimal_spans(folded_description, min_span_bytes):
            if span in folded_prompt and span not in folded_original and span not in folded_name:
                yield _accentless_letters, span
    for text in image_texts:
        for span in minimal_spans(letters_only(text), min_span_bytes):
            if span in prompt_letters and span not in original_letters:
                yield letters_only, span
        for span in minimal_spans(_accentless_letters(text), min_span_bytes):
            if span in folded_prompt and span not in folded_original:
                yield _accentless_letters, span


def carries_reference_text(
    prompt: str,
    *,
    original: str,
    shown: Iterable[RetrievedConcept],
    min_span_bytes: int,
) -> bool:
    """Whether ``prompt`` repeats shown concept text that the user's ``original`` does not hold.

    ``shown`` are the concepts as the model saw them (bounded descriptions). A concept's name is
    never a leak: naming the thing is what a rewrite is for.
    """

    return next(_matches(prompt, original, shown, (), min_span_bytes), None) is not None


def carries_image_text(
    prompt: str, *, original: str, image_texts: Iterable[str], min_span_bytes: int
) -> bool:
    """Whether ``prompt`` repeats text an OCR reader found in a reference image (decision 760).

    Same span rule as ``carries_reference_text`` (letters, digits and marks of the NFKC casefolded
    form, plus the accent-folded form; spans of at least ``min_span_bytes`` UTF-8 bytes; spans the
    user's own ``original`` holds are exempt) applied to the read text instead of a concept
    description. A read text shorter than ``min_span_bytes`` is below the profile's density bound
    and never matches. No word model: meaning comes from the reader, structure from Unicode.
    """

    return next(_matches(prompt, original, (), image_texts, min_span_bytes), None) is not None


def reference_match_lines(
    lines: Sequence[str],
    *,
    original: str,
    shown: Iterable[RetrievedConcept],
    image_texts: Iterable[str],
    min_span_bytes: int,
) -> frozenset[tuple[int, int]] | None:
    """Inclusive OCR line ranges for every occurrence, or None for ambiguous attribution.

    Never remove preserved lines before matching. A span can cross their boundaries, and
    repeated occurrences can belong to different boxes. An empty set means no match.
    """
    text = "\n".join(lines)
    locations: set[tuple[int, int]] = set()
    streams: dict[Callable[[str], str], tuple[str, list[int]]] = {}
    for fold, span in _matches(text, original, shown, image_texts, min_span_bytes):
        if fold is _spaced:
            # Concept IDs are single tokens. A line break is an ID boundary.
            if not span or " " in span:
                return None
            hits = {(i, i) for i, line in enumerate(lines) if _id_carried(span, fold(line))}
            if not hits:
                return None
            locations.update(hits)
            continue
        if fold not in streams:
            parts = [fold(line) for line in lines]
            joined = "".join(parts)
            if joined != fold(text):
                # Combining characters can compose across a removed line separator.
                return None
            streams[fold] = joined, [i for i, part in enumerate(parts) for _ in part]
        stream, owners = streams[fold]
        offset = stream.find(span)
        while offset >= 0:
            locations.add((owners[offset], owners[offset + len(span) - 1]))
            offset = stream.find(span, offset + 1)
    return frozenset(locations)


__all__ = [
    "REFERENCE_TEXT_LEAK",
    "carries_image_text",
    "carries_reference_text",
    "letters_only",
    "minimal_spans",
    "reference_match_lines",
]
