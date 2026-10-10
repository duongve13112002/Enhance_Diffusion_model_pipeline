"""Text projections that turn authoritative knowledge records into index text (N076).

``canonical_json_v1`` is the legacy whole-payload JSON string. ``semantic_text_v2`` is a
field allowlist: only concept labels, the string value of a depiction-style assertion and
known facet values can reach the text. Identifiers, hashes, URLs, licences, lifecycle,
review and provenance fields have no path into it, so a new payload field is excluded
until a rule here names it. The one string serves both dense and lexical search.

This module is pure (standard library only) so configuration, retrieval and the index
builder can share the projection ids without import cycles.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, get_args

TextProjection = Literal["canonical_json_v1", "semantic_text_v2"]
TEXT_PROJECTIONS: tuple[str, ...] = get_args(TextProjection)

# Protocol-bound: guards the embedding window (about 3 characters per token against an
# 8192-token window with room for the query prefix). A longer projection is a defect.
MAX_PROJECTION_CHARACTERS = 8_192

# Protocol-bound text frames; they are part of the projection id, so a wording change is a
# new projection version.
_ALIASES_FRAME = "Also known as: "
_DEPICTS_FRAME = "Depicts: "
_DEPICTS_PREDICATE = "depicts"


class TextProjectionError(ValueError):
    """The projection input has no indexable semantic text or exceeds its bound."""


@dataclass(frozen=True, slots=True)
class AssertionTextFacts:
    """The only assertion inputs the semantic projection reads.

    ``preferred_label`` and ``label_values`` are set only when the subject is a concept;
    mapping keys of concept labels are opaque and are deliberately not part of this type.
    """

    preferred_label: str | None
    label_values: tuple[str, ...]
    predicate: str
    object_or_value: object


def semantic_text_v2(
    assertions: Sequence[AssertionTextFacts],
    known_facets: Sequence[tuple[str, str]],
) -> str:
    """Build the plain-text projection from ordered assertion facts and known facets."""

    lines: list[str] = []
    seen: set[str] = set()
    for item in assertions:
        if item.preferred_label is not None:
            label = _clean(item.preferred_label)
            if label and _remember(seen, label):
                lines.append(label)
            aliases = sorted(
                {
                    _clean(value)
                    for value in item.label_values
                    if _clean(value) and _fold(_clean(value)) not in seen
                },
                key=_fold,
            )
            added = [alias for alias in aliases if _remember(seen, alias)]
            if added:
                lines.append(_ALIASES_FRAME + "; ".join(added))
        value = item.object_or_value
        if not isinstance(value, str) or not _clean(value):
            continue
        text = _clean(value)
        predicate = _clean(item.predicate).replace("_", " ")
        if item.predicate == _DEPICTS_PREDICATE:
            if _remember(seen, text):
                lines.append(_DEPICTS_FRAME + text)
        elif predicate and _remember(seen, text):
            lines.append(f"{predicate}: {text}")
    for name, value in sorted(known_facets):
        cleaned = _clean(value)
        if cleaned:
            lines.append(f"{_clean(name)}: {cleaned}")
    text_out = "\n".join(lines)
    if not text_out:
        raise TextProjectionError("semantic projection has no indexable text")
    if len(text_out) > MAX_PROJECTION_CHARACTERS:
        raise TextProjectionError("semantic projection exceeds its character bound")
    return text_out


def _clean(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def _fold(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def _remember(seen: set[str], value: str) -> bool:
    key = _fold(value)
    if key in seen:
        return False
    seen.add(key)
    return True
