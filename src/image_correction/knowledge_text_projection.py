"""Text projections that turn authoritative knowledge records into index text (N076).

``canonical_json_v1`` is the legacy whole-payload JSON string. ``semantic_text_v2`` is an
allowlist of values, closed on three axes:

- fields: concept labels, the string value of an admitted predicate and known facet values;
- predicates: only the names in ``SEMANTIC_PREDICATE_FRAMES`` (the knowledge contract leaves
  ``ReferenceAssertion.predicate`` an open string, so a predicate is admitted here by name or
  its value is omitted);
- facets: only the names in ``SEMANTIC_FACET_NAMES``, the vocabulary the applicability gates
  read.

Identifier, hash, URL, licence, lifecycle, review and provenance fields have no path into
the text under any field, predicate or facet name (a curator free-text value in an allowed
field, such as a label or a ``depicts`` value, is projected as written and can still contain
a URL); a new payload field, predicate or
facet is excluded until a rule here names it, and naming one is a new projection version.
The text is also a pure function of the record content: every ordering below is total, so
the same store yields the same bytes in every process and hash seed. The one string serves
both dense and lexical search.

This module is pure (standard library only) so configuration, retrieval and the index
builder can share the projection ids without import cycles.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, get_args

TextProjection = Literal["canonical_json_v1", "semantic_text_v2"]
TEXT_PROJECTIONS: tuple[str, ...] = get_args(TextProjection)

# Protocol-bound sanity cap on one projection; a longer text is a defect, never truncated.
# It is independent of the embedding model: the configured ``max_input_characters`` of the
# embedding service is what bounds the text the model actually receives.
MAX_PROJECTION_CHARACTERS = 8_192

# Protocol-bound text frame; it is part of the projection id, so a wording change is a new
# projection version.
_ALIASES_FRAME = "Also known as: "

# Admitted assertion predicates and their text frames (protocol-bound, part of the projection
# id). ``depicts`` is the only predicate the real import package uses (N076 2.4: 39 of 39
# assertions) and its value is the free-text description of what the image shows. Any other
# predicate is omitted from the text; its value stays in the evidence document.
SEMANTIC_PREDICATE_FRAMES: Mapping[str, str] = MappingProxyType({"depicts": "Depicts: "})

# Admitted facet names: the applicability gate vocabulary (``_FACETS_BY_GATE`` in
# ``knowledge_index``, pinned equal by a test). The store accepts any facet name, so the name
# is part of the allowlist, not only the value.
SEMANTIC_FACET_NAMES: frozenset[str] = frozenset(
    {
        "jurisdiction",
        "locale",
        "organization",
        "branch_or_unit",
        "role",
        "role_or_duty",
        "rank",
        "version",
        "valid_time",
        "depiction_time",
        "season",
        "season_or_climate",
    }
)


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
            # Total order: values equal under folding (Mug, mug, MUG) tie-break on their
            # code points, so the spelling kept never depends on set or hash order.
            aliases = sorted(
                {_clean(value) for value in item.label_values if _clean(value)},
                key=lambda value: (_fold(value), value),
            )
            added = [alias for alias in aliases if _remember(seen, alias)]
            if added:
                lines.append(_ALIASES_FRAME + "; ".join(added))
        frame = SEMANTIC_PREDICATE_FRAMES.get(item.predicate)
        value = item.object_or_value
        if frame is None or not isinstance(value, str) or not _clean(value):
            continue
        text = _clean(value)
        if _remember(seen, text):
            lines.append(frame + text)
    for name, value in sorted(known_facets):
        cleaned = _clean(value)
        if name in SEMANTIC_FACET_NAMES and cleaned:
            lines.append(f"{name}: {cleaned}")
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
