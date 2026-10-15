"""Text projections that turn authoritative knowledge records into index text (N076).

``canonical_json_v1`` is the legacy whole-payload JSON string. ``semantic_text_v3`` is
``semantic_text_v2`` plus each concept's curator description (R3-KB-IMPORT). ``semantic_text_v2``
is an allowlist of values, closed on three axes:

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

import math
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, get_args

TextProjection = Literal["canonical_json_v1", "semantic_text_v2", "semantic_text_v3"]
TEXT_PROJECTIONS: tuple[str, ...] = get_args(TextProjection)

# Protocol-bound sanity cap on one projection; a longer text is a defect, never truncated.
# It is independent of the embedding model: the configured ``max_input_characters`` of the
# embedding service is what bounds the text the model actually receives.
MAX_PROJECTION_CHARACTERS = 8_192

# Protocol-bound text frame; it is part of the projection id, so a wording change is a new
# projection version.
_ALIASES_FRAME = "Also known as: "
# Protocol-bound frame of ``semantic_text_v3``: the curator's concept description.
_DESCRIPTION_FRAME = "Description: "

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


# Lexical index forms (protocol-bound ids; each names its FTS5 columns and tokenizer, and a
# change is a new id). ``unicode61_v1`` is the legacy single column with
# ``tokenize='unicode61'``. ``exact_folded_vi_v1`` keeps the original text with diacritics
# significant (``unicode61 remove_diacritics 0``) beside a shadow column folded by
# ``fold_lexical_text``, so "banh bot loc" and "dong" find "Bánh bột lọc" and "đồng", while
# an exact-accent match scores on both columns and ranks first. SQLite's own
# ``remove_diacritics 2`` never folds ``đ`` (U+0111 has no decomposition), hence the shadow.
LexicalForm = Literal["unicode61_v1", "exact_folded_vi_v1"]
LexicalColumn = Literal["exact", "folded"]
LEXICAL_FORMS: tuple[str, ...] = get_args(LexicalForm)
LEXICAL_FORM_COLUMNS: Mapping[str, tuple[LexicalColumn, ...]] = MappingProxyType(
    {"unicode61_v1": ("exact",), "exact_folded_vi_v1": ("exact", "folded")}
)
# Letters with no canonical decomposition that the Vietnamese fold maps explicitly.
_FOLD_LETTERS = str.maketrans({"đ": "d", "Đ": "D"})


def fold_lexical_text(value: str) -> str:
    """The ``exact_folded_vi_v1`` fold: ``đ``→``d``, NFD, drop nonspacing marks, casefold, NFC."""

    decomposed = unicodedata.normalize("NFD", value.translate(_FOLD_LETTERS))
    stripped = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return unicodedata.normalize("NFC", stripped.casefold())


# Protocol-bound range of one FTS5 bm25 column weight. bm25 adds the weight per matched term
# into the frequency inside its saturation (k1 = 1.2): far above k1 every matching row
# saturates to the same score (and 1e308 overflows to NULL), so the weight stops ranking;
# the reciprocal floor keeps the score far from float underflow (1e-300 scores every row 0).
# The profile chooses the weights inside this range.
MIN_LEXICAL_COLUMN_WEIGHT = 0.01
MAX_LEXICAL_COLUMN_WEIGHT = 100.0


def validate_lexical_column_weights(
    form: str, weights: Mapping[LexicalColumn, float]
) -> Mapping[LexicalColumn, float]:
    """Every column of the form has one finite weight in the bm25 range, and no other key."""

    columns = LEXICAL_FORM_COLUMNS.get(form)
    if columns is None or set(weights) != set(columns):
        raise ValueError("lexical_column_weights must name exactly the lexical form's columns")
    if any(
        not math.isfinite(value)
        or not MIN_LEXICAL_COLUMN_WEIGHT <= value <= MAX_LEXICAL_COLUMN_WEIGHT
        for value in weights.values()
    ):
        raise ValueError(
            f"lexical column weights must be finite, from {MIN_LEXICAL_COLUMN_WEIGHT} "
            f"to {MAX_LEXICAL_COLUMN_WEIGHT}"
        )
    return weights


def max_v3_description_characters(max_label_characters: int) -> int:
    """The longest description whose concept still fits ``semantic_text_v3``.

    Room is kept for the label line, the description frame and a ``depicts`` line whose
    value is another label of the same bound, joined by two line breaks.
    """

    depicts = SEMANTIC_PREDICATE_FRAMES["depicts"]
    return (
        MAX_PROJECTION_CHARACTERS
        - 2 * max_label_characters
        - len(_DESCRIPTION_FRAME)
        - len(depicts)
        - 2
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
    # The concept description; only ``semantic_text_v3`` reads it.
    description: str | None = None


def semantic_text_v2(
    assertions: Sequence[AssertionTextFacts],
    known_facets: Sequence[tuple[str, str]],
) -> str:
    """Build the plain-text projection from ordered assertion facts and known facets."""

    return _semantic_text(assertions, known_facets, with_description=False)


def semantic_text_v3(
    assertions: Sequence[AssertionTextFacts],
    known_facets: Sequence[tuple[str, str]],
) -> str:
    """``semantic_text_v2`` plus a ``Description:`` line after each concept's labels."""

    return _semantic_text(assertions, known_facets, with_description=True)


def _semantic_text(
    assertions: Sequence[AssertionTextFacts],
    known_facets: Sequence[tuple[str, str]],
    *,
    with_description: bool,
) -> str:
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
            description = _clean(item.description or "")
            if with_description and description and _remember(seen, description):
                lines.append(_DESCRIPTION_FRAME + description)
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
