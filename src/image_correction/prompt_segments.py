"""Language-neutral segmentation of an authoritative prompt into source-bound units.

The application, not the planner model, owns every character offset. Segments come
from the prompt's own syntax (tags, JSON scalar leaves, XML text/attribute values)
or, for prose, from sentence punctuation. No vocabulary or language-specific
morphology is used, so any language or script is segmented the same way.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

from image_correction.audit_plan import RequirementKind
from image_correction.json_depth import decode_string_token, require_json_depth
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat, TagToken

if TYPE_CHECKING:
    from image_correction.config import CorrectionSettings

# Structural key names that explicitly declare a requirement kind in tags, JSON and XML are the
# profile's ``correction.declared_kind_keys`` (decision 589), bound once when the profile loads
# (``bind_declared_kind_keys``). The source holds no key list; an unbound process refuses.
_declared_kind_keys: Mapping[str, RequirementKind] | None = None


def bind_declared_kind_keys(keys: Mapping[str, str]) -> None:
    """Bind the profile's key-to-kind map (lower-cased keys, ``RequirementKind`` values).

    Process-wide like the other profile-bound runtime registries; a second call replaces it.
    """

    bound: dict[str, RequirementKind] = {}
    for name, kind in keys.items():
        if not name or name != name.strip().casefold():
            raise PromptSegmentationError("declared kind key must be a non-empty case-folded name")
        try:
            bound[name] = RequirementKind(kind)
        except ValueError as error:
            raise PromptSegmentationError("declared kind key names an unknown kind") from error
    global _declared_kind_keys
    _declared_kind_keys = bound


def bind_profile_declared_kind_keys(correction: CorrectionSettings) -> None:
    """Bind ``correction.declared_kind_keys`` of a loaded runtime profile."""

    bind_declared_kind_keys(correction.declared_kind_keys)


def declared_kind_keys() -> Mapping[str, RequirementKind]:
    """The bound map; refuses when no profile bound one (never a built-in table)."""

    if _declared_kind_keys is None:
        raise PromptSegmentationError(
            "correction.declared_kind_keys is not bound: load a runtime profile first"
        )
    return _declared_kind_keys


# Sentence terminators followed by whitespace, or full-width/CJK terminators and newlines.
_PROSE_BOUNDARY = re.compile(r"(?<=[.!?;])\s+|[\u3002\uff01\uff1f\uff1b\r\n]+")
_JSON_SCALAR = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null")
_XML_TOKEN = re.compile(
    r"<!--.*?-->"
    r"|<!\[CDATA\[(?P<cdata>.*?)\]\]>"
    r"|<\?.*?\?>"
    r"|<!DOCTYPE[^>]*>"
    r"|</\s*(?P<close>[^\s>]+)\s*>"
    r"|<\s*(?P<open>[^\s/>!?]+)(?P<attrs>(?:\s+[^\s=/>]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)\s*"
    r"(?P<selfclose>/?)>",
    re.DOTALL,
)
_XML_ATTRIBUTE = re.compile(r"([^\s=/>]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


class PromptSegmentationError(ValueError):
    """The prompt could not be segmented with exact source offsets."""


@dataclass(frozen=True, slots=True)
class PromptSegment:
    """One source-bound unit whose text is exactly ``raw[start:end]``."""

    index: int
    locator: str
    start: int
    end: int
    text: str
    declared_kind: RequirementKind | None
    # The innermost key or tag of the segment (JSON, XML), as the prompt spells it.
    context: str | None = None
    # Every key or tag from the root to the segment, innermost last (JSON, XML), verbatim.
    path: tuple[str, ...] = ()
    # False when an ancestor key is not a declared kind key: the declared kind then cannot
    # be trusted alone, because a key above it (in any language) may negate the whole branch.
    path_declared: bool = True


# Parser bound (class protocol-bound, reason parse-shape): the key paths sent to the planner
# repeat each ancestor key once per segment, so a deep object with many leaves would multiply
# the prompt. The prompt is refused when the repeated path characters exceed this multiple of
# the prompt's own length; nothing is ever cut. It bounds the parse of a hostile document and
# is not a deployment value.
MAX_PATH_GROWTH = 16

_Piece = tuple[str, int, int, RequirementKind | None, tuple[str, ...]]


def segment_prompt(envelope: PromptEnvelope) -> tuple[PromptSegment, ...]:
    """Split the authoritative raw prompt into ordered, non-overlapping segments."""

    raw = envelope.raw_content
    declared_keys = declared_kind_keys()
    pieces: list[_Piece]
    parsed = envelope.parse_status is ParseStatus.PARSED
    if parsed and envelope.declared_format is PromptFormat.TAGS:
        pieces = _tag_pieces(raw, envelope.parsed_content)
    elif parsed and envelope.declared_format is PromptFormat.JSON:
        pieces = _json_pieces(raw)
    elif parsed and envelope.declared_format is PromptFormat.XML:
        try:
            pieces = _xml_pieces(raw)
        except PromptSegmentationError:
            pieces = _prose_pieces(raw)
    else:
        pieces = _prose_pieces(raw)
    segments: list[PromptSegment] = []
    for locator, start, end, kind, path in pieces:
        start, end = _trim(raw, start, end)
        if end <= start or not raw[start:end].strip():
            continue
        segments.append(
            PromptSegment(
                index=len(segments),
                locator=locator,
                start=start,
                end=end,
                text=raw[start:end],
                declared_kind=kind,
                context=path[-1] if path else None,
                path=path,
                path_declared=all(name.casefold() in declared_keys for name in path[:-1]),
            )
        )
    for earlier, later in pairwise(segments):
        if later.start < earlier.end:
            raise PromptSegmentationError("prompt segments overlap")
    repeated = sum(len(name) for item in segments if len(item.path) > 1 for name in item.path)
    if repeated > MAX_PATH_GROWTH * len(raw):
        raise PromptSegmentationError("prompt key paths exceed the segmentation bound")
    return tuple(segments)


def _trim(raw: str, start: int, end: int) -> tuple[int, int]:
    while start < end and raw[start].isspace():
        start += 1
    while end > start and raw[end - 1].isspace():
        end -= 1
    return start, end


def _tag_pieces(
    raw: str,
    parsed: object,
) -> list[_Piece]:
    if not isinstance(parsed, (tuple, list)):
        return _prose_pieces(raw)
    pieces: list[_Piece] = []
    for position, token in enumerate(parsed, start=1):
        if not isinstance(token, TagToken) or raw[token.start : token.end] != token.value:
            raise PromptSegmentationError("tag token does not match its source span")
        locator = f"tag[{position}]"
        separator = ":" if ":" in token.value else "=" if "=" in token.value else None
        if separator is not None:
            declared, value = token.value.split(separator, 1)
            kind = declared_kind_keys().get(declared.strip().casefold())
            if kind is not None and value.strip():
                value_start = token.start + len(declared) + len(separator)
                pieces.append((locator, value_start, token.end, kind, ()))
                continue
        pieces.append((locator, token.start, token.end, None, ()))
    return pieces


def _prose_pieces(raw: str) -> list[_Piece]:
    pieces: list[_Piece] = []
    start = 0
    for boundary in _PROSE_BOUNDARY.finditer(raw):
        pieces.append((f"sentence[{len(pieces) + 1}]", start, boundary.start(), None, ()))
        start = boundary.end()
    pieces.append((f"sentence[{len(pieces) + 1}]", start, len(raw), None, ()))
    return pieces


@dataclass(slots=True)
class _JsonLeaf:
    pointer: str
    start: int
    end: int
    key: str | None
    value: object
    # The object keys from the root to this leaf; arrays add none.
    path: tuple[str, ...] = ()


_JSON_DECODER = json.JSONDecoder()


def _json_string(raw: str, index: int) -> tuple[str, int]:
    """Decode the JSON string starting at ``raw[index] == '"'`` and return its end."""

    value, end = decode_string_token(_JSON_DECODER, raw, index)
    if not isinstance(value, str):
        raise PromptSegmentationError("JSON string token is invalid")
    return value, end


# Protocol-bound ceiling retained from the original recursive segment walker.
MAX_SEGMENT_JSON_DEPTH = 256


def _json_pieces(raw: str) -> list[_Piece]:
    try:
        require_json_depth(raw, max_depth=MAX_SEGMENT_JSON_DEPTH)
    except ValueError:
        raise PromptSegmentationError("JSON nesting exceeds the segmentation bound") from None
    leaves: list[_JsonLeaf] = []
    declared: dict[int, RequirementKind] = {}
    dropped: set[int] = set()

    def skip(index: int) -> int:
        while index < len(raw) and raw[index] in " \t\r\n":
            index += 1
        return index

    def child_pointer(pointer: str, token: str) -> str:
        escaped = token.replace("~", "~0").replace("/", "~1")
        return f"/{escaped}" if pointer == "/" else f"{pointer}/{escaped}"

    def value(index: int, pointer: str, key: str | None, depth: int, keys: tuple[str, ...]) -> int:
        if depth > MAX_SEGMENT_JSON_DEPTH:
            raise PromptSegmentationError("JSON nesting exceeds the segmentation bound")
        index = skip(index)
        if index >= len(raw):
            raise PromptSegmentationError("JSON ended unexpectedly")
        character = raw[index]
        if character == "{":
            members: dict[str, int] = {}
            index = skip(index + 1)
            if raw[index] == "}":
                return index + 1
            while True:
                if raw[index] != '"':
                    raise PromptSegmentationError("JSON object key is invalid")
                name, index = _json_string(raw, index)
                index = skip(index)
                if raw[index] != ":":
                    raise PromptSegmentationError("JSON object separator is invalid")
                first_leaf = len(leaves)
                index = value(
                    index + 1, child_pointer(pointer, name), name, depth + 1, (*keys, name)
                )
                if len(leaves) == first_leaf + 1:
                    members[name] = first_leaf
                index = skip(index)
                if raw[index] == ",":
                    index = skip(index + 1)
                    continue
                if raw[index] == "}":
                    break
                raise PromptSegmentationError("JSON object delimiter is invalid")
            _bind_declared_object(members, leaves, declared, dropped)
            return index + 1
        if character == "[":
            index = skip(index + 1)
            if raw[index] == "]":
                return index + 1
            position = 0
            while True:
                index = value(index, child_pointer(pointer, str(position)), key, depth + 1, keys)
                position += 1
                index = skip(index)
                if raw[index] == ",":
                    index = skip(index + 1)
                    continue
                if raw[index] == "]":
                    return index + 1
                raise PromptSegmentationError("JSON array delimiter is invalid")
        if character == '"':
            decoded, end = _json_string(raw, index)
            leaves.append(_JsonLeaf(pointer, index + 1, end - 1, key, decoded, keys))
            return end
        match = _JSON_SCALAR.match(raw, index)
        if match is None:
            raise PromptSegmentationError("JSON scalar is invalid")
        if match.group(0) != "null":
            leaves.append(_JsonLeaf(pointer, match.start(), match.end(), key, match.group(0), keys))
        return match.end()

    try:
        end = value(0, "/", None, 0, ())
    except (IndexError, ValueError) as error:
        raise PromptSegmentationError("JSON prompt cannot be segmented") from error
    if skip(end) != len(raw):
        raise PromptSegmentationError("JSON prompt has trailing content")
    pieces: list[_Piece] = []
    for position, leaf in enumerate(leaves):
        if position in dropped:
            continue
        kind = declared.get(position)
        if kind is None and leaf.key is not None:
            kind = declared_kind_keys().get(leaf.key.casefold())
        pieces.append((leaf.pointer, leaf.start, leaf.end, kind, leaf.path))
    return pieces


def _bind_declared_object(
    members: Mapping[str, int],
    leaves: Sequence[_JsonLeaf],
    declared: dict[int, RequirementKind],
    dropped: set[int],
) -> None:
    """Treat ``{"kind": ..., "text": ...}`` as one explicitly typed requirement."""

    if "kind" not in members or "text" not in members:
        return
    kind_leaf = leaves[members["kind"]]
    if not isinstance(kind_leaf.value, str):
        return
    try:
        kind = RequirementKind(kind_leaf.value)
    except ValueError:
        return
    declared[members["text"]] = kind
    dropped.add(members["kind"])


def _xml_pieces(raw: str) -> list[_Piece]:
    pieces: list[_Piece] = []
    stack: list[tuple[str, str, RequirementKind | None, dict[str, int]]] = []
    root_seen = False
    text_counts: dict[str, int] = {}

    def add_text(start: int, end: int) -> None:
        if not stack:
            if raw[start:end].strip():
                raise PromptSegmentationError("XML text outside the root element")
            return
        _tag, xpath, kind, _children = stack[-1]
        text_counts[xpath] = text_counts.get(xpath, 0) + 1
        path = tuple(entry[0] for entry in stack)
        pieces.append((f"{xpath}/text()[{text_counts[xpath]}]", start, end, kind, path))

    position = 0
    for token in _XML_TOKEN.finditer(raw):
        add_text(position, token.start())
        position = token.end()
        if token.group("cdata") is not None:
            add_text(token.start("cdata"), token.end("cdata"))
        elif token.group("close") is not None:
            if not stack or stack[-1][0] != token.group("close"):
                raise PromptSegmentationError("XML closing tag does not match")
            stack.pop()
        elif token.group("open") is not None:
            tag = token.group("open")
            if stack:
                siblings = stack[-1][3]
                siblings[tag] = siblings.get(tag, 0) + 1
                xpath = f"{stack[-1][1]}/{tag}[{siblings[tag]}]"
            else:
                if root_seen:
                    raise PromptSegmentationError("XML has more than one root element")
                root_seen = True
                xpath = f"/{tag}[1]"
            attributes_start = token.start("attrs")
            kind: RequirementKind | None = None
            for attribute in _XML_ATTRIBUTE.finditer(token.group("attrs")):
                name = attribute.group(1)
                group = 2 if attribute.group(2) is not None else 3
                if name == "kind":
                    try:
                        kind = RequirementKind(attribute.group(group))
                    except ValueError:
                        kind = None
                    continue
                pieces.append(
                    (
                        f"{xpath}/@{name}",
                        attributes_start + attribute.start(group),
                        attributes_start + attribute.end(group),
                        None,
                        (*(entry[0] for entry in stack), f"{tag}@{name}"),
                    )
                )
            if kind is None:
                kind = declared_kind_keys().get(tag.casefold())
            if not token.group("selfclose"):
                stack.append((tag, xpath, kind, {}))
    add_text(position, len(raw))
    if stack or not root_seen:
        raise PromptSegmentationError("XML elements are not balanced")
    return pieces


def locate_excerpt(
    raw: str,
    segment: PromptSegment,
    excerpt: str,
    *,
    prefer_exact: bool = True,
) -> tuple[int, int] | None:
    """Locate an exact NFC model quote and return its authoritative raw offsets."""

    found = excerpt_occurrences(raw, segment, excerpt, prefer_exact=prefer_exact)
    return found[0] if found else None


def _nfc_raw_characters(text: str) -> list[tuple[str, int, int]]:
    """Canonical decomposition, ordering and composition with source provenance.

    Combining classes and the zero starter class implement Unicode normalization,
    not a script/word boundary. An uncomposed mark retains its own raw span.
    """

    decomposed: list[tuple[str, int, int]] = []
    marks: list[tuple[str, int, int]] = []
    for index, character in enumerate(text):
        for part in unicodedata.normalize("NFD", character):
            entry = (part, index, index + 1)
            if unicodedata.combining(part):
                marks.append(entry)
            else:
                decomposed.extend(sorted(marks, key=lambda item: unicodedata.combining(item[0])))
                marks.clear()
                decomposed.append(entry)
    decomposed.extend(sorted(marks, key=lambda item: unicodedata.combining(item[0])))

    composed: list[tuple[str, int, int]] = []
    starter: int | None = None
    previous_class = 0
    for character, start, end in decomposed:
        combining_class = unicodedata.combining(character)
        if starter is not None and (previous_class == 0 or previous_class < combining_class):
            first, first_start, first_end = composed[starter]
            combined = unicodedata.normalize("NFC", first + character)
            if len(combined) == 1:
                composed[starter] = (combined, min(first_start, start), max(first_end, end))
                continue
        composed.append((character, start, end))
        if combining_class == 0:
            starter = len(composed) - 1
        previous_class = combining_class
    return composed


def nfc_occurrences(text: str, quote: str) -> tuple[tuple[int, int], ...]:
    """Exact NFC matches with contiguous raw slices that reproduce the quote."""

    needle = unicodedata.normalize("NFC", quote)
    if not needle:
        return ()
    characters = _nfc_raw_characters(text)
    normalized = "".join(character for character, _, _ in characters)
    # Never trust provenance from a normalization that disagrees with the library.
    if normalized != unicodedata.normalize("NFC", text):
        return ()
    found: set[tuple[int, int]] = set()
    at = normalized.find(needle)
    while at >= 0:
        selected = characters[at : at + len(needle)]
        start = min(part[1] for part in selected)
        end = max(part[2] for part in selected)
        if unicodedata.normalize("NFC", text[start:end]) == needle:
            found.add((start, end))
        at = normalized.find(needle, at + 1)
    return tuple(sorted(found))


def occurs_as_whole_words(text: str, quote: str) -> bool:
    """Legacy API: exact NFC occurrence only; word shape has no binding authority."""

    return bool(quote) and unicodedata.normalize("NFC", quote) in unicodedata.normalize("NFC", text)


def contextual_excerpt_occurrences(
    raw: str, segment: PromptSegment, excerpt: str, left: str, right: str
) -> tuple[tuple[int, int], ...]:
    """Resolve a verbatim context window and a contiguous focus with raw provenance."""
    normalize = unicodedata.normalize
    prefix, focus, suffix = (normalize("NFC", text) for text in (left, excerpt, right))
    window = left + excerpt + right
    if not focus or normalize("NFC", window) != prefix + focus + suffix:
        return ()
    text = raw[segment.start : segment.end]
    matches: set[tuple[int, int]] = set()
    for start, end in nfc_occurrences(text, window):
        actual = text[start:end]
        for first, last in nfc_occurrences(actual, focus):
            if normalize("NFC", actual[:first]) != prefix:
                continue
            if normalize("NFC", actual[last:]) != suffix:
                continue
            first_raw, last_raw = start + first, start + last
            if any(
                offset < len(text) and unicodedata.category(text[offset]).startswith("M")
                for offset in (first_raw, last_raw)
            ):
                continue
            matches.add((segment.start + first_raw, segment.start + last_raw))
    return tuple(sorted(matches))


def excerpt_is_ambiguous(
    raw: str,
    segment: PromptSegment,
    excerpt: str,
    *,
    prefer_exact: bool = True,
    any_case: bool = False,
) -> bool:
    """Whether the exact NFC quote identifies more than one raw span."""

    return len(excerpt_occurrences(raw, segment, excerpt)) > 1


def excerpt_occurrences(
    raw: str, segment: PromptSegment, excerpt: str, *, prefer_exact: bool = True
) -> tuple[tuple[int, int], ...]:
    """Exact NFC occurrences inside a segment, returned as authoritative raw offsets."""

    return tuple(
        (segment.start + start, segment.start + end)
        for start, end in nfc_occurrences(raw[segment.start : segment.end], excerpt)
    )


def _is_clean_span_cut(text: str, pos: int) -> bool:
    if pos <= 0 or pos >= len(text):
        return True
    right_cat = unicodedata.category(text[pos])
    if right_cat.startswith("M"):
        return False
    index = pos - 1
    while index > 0 and unicodedata.category(text[index]).startswith("M"):
        index -= 1
    left_cat = unicodedata.category(text[index])
    if left_cat in {"Ll", "Lu", "Lt"} and right_cat in {"Ll", "Lu", "Lt"}:
        return False
    return not (left_cat.startswith("N") and right_cat.startswith("N"))


def spans_coincide(
    left: tuple[int, int],
    right: tuple[int, int],
    *,
    owner: tuple[int, int] | None = None,
    text: str | None = None,
) -> bool:
    """Return whether two non-empty half-open spans structurally contain one another."""

    left_start, left_end = left
    right_start, right_end = right
    if left_start < 0 or left_start >= left_end or right_start < 0 or right_start >= right_end:
        return False
    if text is not None and (left_end > len(text) or right_end > len(text)):
        return False
    if owner is not None:
        owner_start, owner_end = owner
        if (
            owner_start < 0
            or owner_start >= owner_end
            or left_start < owner_start
            or left_end > owner_end
            or right_start < owner_start
            or right_end > owner_end
        ):
            return False
    if left == right:
        if text is None:
            return True
        return _is_clean_span_cut(text, left_start) and _is_clean_span_cut(text, left_end)
    if left_start <= right_start and right_end <= left_end:
        outer_start, outer_end, inner_start, inner_end = (
            left_start,
            left_end,
            right_start,
            right_end,
        )
    elif right_start <= left_start and left_end <= right_end:
        outer_start, outer_end, inner_start, inner_end = (
            right_start,
            right_end,
            left_start,
            left_end,
        )
    else:
        return False
    if text is None:
        return True
    if outer_start < inner_start and not _is_clean_span_cut(text, inner_start):
        return False
    if inner_end < outer_end and not _is_clean_span_cut(text, inner_end):
        return False
    return _is_clean_span_cut(text, outer_start) and _is_clean_span_cut(text, outer_end)


__all__ = [
    "PromptSegment",
    "PromptSegmentationError",
    "bind_declared_kind_keys",
    "bind_profile_declared_kind_keys",
    "declared_kind_keys",
    "excerpt_is_ambiguous",
    "excerpt_occurrences",
    "locate_excerpt",
    "segment_prompt",
    "spans_coincide",
]
