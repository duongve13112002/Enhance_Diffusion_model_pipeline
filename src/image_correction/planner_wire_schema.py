"""Versioned, per-request JSON Schema for requirement-planner replies.

The schema is deliberately small so that a grammar-constrained local model can
satisfy it: providers return segment indices, kinds, verbatim excerpts and
optional zero-based entity references within the same reply.
The local ``RequirementPlannerPayload`` model and source binding remain the
final authority for every invariant a grammar cannot express.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any, Final, get_args

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    LANGUAGE_TAG_PATTERN,
    MAX_FIELD_COUNT_VALUE,
    MAX_FIELD_IMAGE_INDEX,
    MAX_LEDGER_REQUIREMENTS,
    MAX_PAYLOAD_LANGUAGES,
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    CountBasisName,
    CountUnitName,
)

# v5 (R-259) adds the required closed ``change_kind`` enum to every requirement item.
# v7 carries the two parallel v6 drafts: (F-REMOVAL) the optional boolean ``requested_edit`` on
# the dependent branch, which is the only one that admits a negative item (a reply that omits it
# means false), and (R-260) the optional root ``clarification`` object (absent = the prompt is
# clear).
PLANNER_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v7"
# T-LANG-MODEL-FIRST: v8 added the optional language fields (``polarity``, quotes, count, image
# index, ``plain_noun_phrase``) and the root ``language`` as flat optionals; LMF-1 run 1 showed that
# a hosted structured-output projection (which drops ``minLength``/``minimum``) lets the model fill
# an optional field with ``""`` or ``0`` instead of omitting it. v9 (part 5) makes that state
# unrepresentable: each field group exists only in the item branch where it applies and is required
# there. It is the revision of a profile with ``requirement_planner.language_fields.mode:
# required``; ``off`` keeps v7 byte for byte.
PLANNER_WIRE_SCHEMA_REVISION_V9 = "requirement-planner-wire-v9"


def planner_wire_schema_revision(language_fields: bool) -> str:
    """The wire revision a request with (or without) the language fields is projected under."""

    return PLANNER_WIRE_SCHEMA_REVISION_V9 if language_fields else PLANNER_WIRE_SCHEMA_REVISION


def _canonical_bytes(value: object) -> bytes:
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ValueError("planner wire schema must be a finite JSON tree") from error


# Characters that must be escaped inside a regular-expression character class.
_CLASS_SPECIAL = frozenset("\\]^-[")
_JSON_UNSAFE = frozenset('"\\')


def excerpt_character_pattern(texts: Sequence[str]) -> str:
    """Return a regex that admits only characters occurring in the given segment texts.

    Both cases of each cased character and a plain space are admitted, so tag words
    joined by separators may be quoted with spaces. A grammar-constrained model can
    then quote in any script but cannot translate or invent unrelated text; exact
    substring binding is still verified by the application.
    """

    characters: set[str] = set()
    for text in texts:
        for character in text:
            if character.isspace() and character != " ":
                continue
            characters.update({character, character.lower(), character.upper()})
    # Grammar converters splice the pattern into the JSON string body, where a quote or
    # backslash would let the model end or corrupt the string. Excerpt binding treats
    # punctuation as a separator, so omitting them cannot hide a requirement.
    admitted = {item for item in characters if len(item) == 1 and item not in _JSON_UNSAFE}
    if not any(item.isalnum() for item in admitted):
        raise ValueError("planner excerpt pattern requires segment text")
    admitted.add(" ")
    escaped = "".join("\\" + item if item in _CLASS_SPECIAL else item for item in sorted(admitted))
    return f"^[{escaped}]+$"


# Protocol-bound partition of ``PolarityName`` (a test pins that the two sides cover it exactly):
# the polarities that never carry a ``negation_quote`` and the ones that must
# (``language_fields`` refuses ``negation_quote_missing`` and ``quote_beside_affirmative``).
UNQUOTED_POLARITIES: Final = ("affirmative", "unknown")
QUOTED_POLARITIES: Final = ("negative", "mixed")
# The one basis that carries ``count_value_high`` (``count_range_shape``).
RANGE_COUNT_BASIS: Final = "range"


def _count_value() -> dict[str, Any]:
    return {"type": "integer", "minimum": 0, "maximum": MAX_FIELD_COUNT_VALUE}


def _polarity_branches(excerpt: dict[str, Any]) -> list[tuple[dict[str, Any], list[str]]]:
    """(properties, required) of the two polarity states; a quote exists only where it applies."""

    def polarity(values: tuple[str, ...]) -> dict[str, Any]:
        return {"polarity": {"type": "string", "enum": list(values)}}

    return [
        (polarity(UNQUOTED_POLARITIES), ["polarity"]),
        (
            {**polarity(QUOTED_POLARITIES), "negation_quote": dict(excerpt)},
            ["polarity", "negation_quote"],
        ),
    ]


def _count_branches(excerpt: dict[str, Any]) -> list[tuple[dict[str, Any], list[str]]]:
    """No count; a single-valued count; a range. Every count field of a state is required there.

    The pre-registered 8-branch fallback (count group left flat) is gone: its flat count group
    is five optional properties in each of its branches, which the provider refuses as well
    (58 optional parameters against the limit of 24; part 5c).
    """

    unit = {"type": "string", "enum": list(get_args(CountUnitName))}
    quote = dict(excerpt)
    single_bases = [item for item in get_args(CountBasisName) if item != RANGE_COUNT_BASIS]
    single = {
        "count_basis": {"type": "string", "enum": single_bases},
        "count_value": _count_value(),
        "count_unit": unit,
        "count_quote": quote,
    }
    ranged = {
        "count_basis": {"type": "string", "const": RANGE_COUNT_BASIS},
        "count_value": _count_value(),
        "count_value_high": _count_value(),
        "count_unit": unit,
        "count_quote": quote,
    }
    return [({}, []), (single, list(single)), (ranged, list(ranged))]


def _image_branches(
    excerpt: dict[str, Any], *, independent: bool
) -> list[tuple[dict[str, Any], list[str]]]:
    """No image reference; or an index and its quote together.

    The index is an integer ``enum`` 1..N, not a ``minimum``: an enum survives the provider
    projection, so 0 cannot be written. ``plain_noun_phrase`` may not be true beside a reference
    (``image_index_beside_plain_noun_phrase``), so the reference branch has no such property at
    all. It is the one optional language field left in a branch (absent means not stated): it
    exists only on the independent-kind branches (entity, global), where the prompt asks for it
    ("on an entity"), because the provider refuses a schema with more than 24 optional
    parameters, counted once per branch that holds them (the provider's own message, part 5c).
    """

    return [
        ({"plain_noun_phrase": {"type": "boolean"}} if independent else {}, []),
        (
            {
                "image_index": {
                    "type": "integer",
                    "enum": list(range(1, MAX_FIELD_IMAGE_INDEX + 1)),
                },
                "image_index_quote": dict(excerpt),
            },
            ["image_index", "image_index_quote"],
        ),
    ]


def _language_branches(
    excerpt: dict[str, Any], *, independent: bool
) -> list[tuple[dict[str, Any], list[str]]]:
    """The product of the independent field-group states (polarity x count x image).

    Quotes reuse the excerpt character pattern (a quote is verbatim segment text); the local
    ``language_fields`` check stays the authority on every relation a grammar cannot express (a
    quote's place in its segment, digits equal to the value, overlap with the NEGATIVE items).
    """

    branches: list[tuple[dict[str, Any], list[str]]] = []
    for pol_properties, pol_required in _polarity_branches(excerpt):
        for count_properties, count_required in _count_branches(excerpt):
            for image_properties, image_required in _image_branches(
                excerpt, independent=independent
            ):
                branches.append(
                    (
                        {**pol_properties, **count_properties, **image_properties},
                        [*pol_required, *count_required, *image_required],
                    )
                )
    return branches


def project_planner_requirement_item_schema(
    segment: dict[str, Any],
    excerpt: dict[str, Any],
    *,
    language_fields: bool = False,
) -> dict[str, Any]:
    """Project the existing binding-kind invariant into disjoint grammar branches.

    ``language_fields`` projects wire-v9: the binding branches are multiplied by the polarity,
    count and image states, so a field exists only in the branch where it applies and is required
    there (no optional field for a model to fill with ``""`` or ``0``). ``False`` is the v7 item
    exactly (the default is the protocol-compatible "no fields" value, every production caller
    passes the profile mode). The language branches hold 20 optional properties in total (the
    provider refuses a schema with more than 24 counted once per branch: part 5c).
    """

    branches = []
    for dependent in (False, True):
        # Keep excerpt before kind in each branch for the small-model grammar.
        properties = {
            "segment": segment,
            "excerpt": excerpt,
            "kind": {
                "type": "string",
                "enum": [
                    kind.value
                    for kind in RequirementKind
                    if (kind in _DEPENDENT_KINDS) == dependent
                ],
            },
            # R-259: the change a repair of this excerpt would make, a closed enum so a small
            # model cannot invent a kind; the local ledger stays the authority on its use.
            "change_kind": {"type": "string", "enum": [kind.value for kind in ChangeKind]},
        }
        if dependent:
            # Optional on purpose: omitted means false, so a model that never removes anything
            # cannot be forced to emit it; the local ledger refuses it on any kind but negative or
            # event (decision 561: on an event it is the edit command).
            properties["requested_edit"] = {"type": "boolean"}
            properties["depends_on"] = {
                "type": "array",
                "maxItems": MAX_LEDGER_REQUIREMENTS,
                "items": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": MAX_LEDGER_REQUIREMENTS - 1,
                },
            }
        required = ["segment", "excerpt", "kind", "change_kind"]
        if not language_fields:
            branches.append(
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": required,
                    "properties": properties,
                }
            )
            continue
        if dependent:
            # wire-v9 only: the provider counts every optional property of every branch against a
            # limit of 24, and ``depends_on`` must stay optional (absent = infer, ``[]`` = an
            # assertion), so the flag is required here. ``false`` is what an omitted flag means
            # (``requested_edit`` defaults to false and is dropped from dumps): nothing is coerced.
            required = [*required, "requested_edit"]
        for extra_properties, extra_required in _language_branches(
            excerpt, independent=not dependent
        ):
            branches.append(
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [*required, *extra_required],
                    "properties": {**properties, **extra_properties},
                }
            )
    # b10883's Python and C++ converters implement anyOf as a grammar union.
    # The kind enums are disjoint; no branch can admit entity/global bindings.
    return {"anyOf": branches}


def project_requirement_planner_wire_schema(
    segment_indices: Sequence[int],
    excerpt_pattern: str,
    *,
    language_fields: bool = False,
) -> dict[str, Any]:
    """Return the reply schema that admits only the given untyped segment indices.

    ``language_fields`` projects wire-v9 (see ``planner_wire_schema_revision``); the default is the
    v7 schema, and every production caller passes the profile's mode explicitly.
    """

    if not isinstance(excerpt_pattern, str) or not excerpt_pattern:
        raise ValueError("planner wire schema requires an excerpt character pattern")
    indices = list(segment_indices)
    if (
        not indices
        or len(indices) > MAX_LEDGER_REQUIREMENTS
        or len(set(indices)) != len(indices)
        or any(type(item) is not int or item < 0 for item in indices)
    ):
        raise ValueError("planner wire schema requires unique non-negative segment indices")
    segment = {"type": "integer", "enum": indices}
    # Length stays enforced locally: some grammar converters ignore length beside a pattern.
    excerpt = {"type": "string", "pattern": excerpt_pattern}
    schema: dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["contract_version", "stage", "requirements", "non_visual"],
        "properties": {
            "contract_version": {"type": "string", "const": PLANNER_PAYLOAD_CONTRACT_VERSION},
            "stage": {"type": "string", "const": "requirement_planning"},
            "requirements": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_LEDGER_REQUIREMENTS,
                "items": project_planner_requirement_item_schema(
                    segment, excerpt, language_fields=language_fields
                ),
            },
            "non_visual": {
                "type": "array",
                "maxItems": MAX_LEDGER_REQUIREMENTS,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["segment", "excerpt"],
                    "properties": {"segment": segment, "excerpt": excerpt},
                },
            },
            "clarification": {
                "type": "object",
                "additionalProperties": False,
                "required": ["interpretation", "question"],
                "properties": {
                    "interpretation": {"type": "string", "enum": ["usable", "none"]},
                    # Length and character classes stay enforced locally, like the excerpt.
                    "question": {"type": "string"},
                },
            },
        },
    }
    if language_fields:
        # ``minItems: 1`` survives the provider projection (0 or 1 only), so ``[]`` cannot be
        # written; the tag shape and the count stay enforced locally.
        schema["properties"]["language"] = {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_PAYLOAD_LANGUAGES,
            "items": {"type": "string", "pattern": LANGUAGE_TAG_PATTERN},
        }
    return schema


def requirement_planner_wire_schema_sha256(
    schema: dict[str, Any], *, revision: str = PLANNER_WIRE_SCHEMA_REVISION
) -> str:
    """Bind the protocol revision and exact canonical schema, without request data."""

    return hashlib.sha256(revision.encode("ascii") + b"\n" + _canonical_bytes(schema)).hexdigest()
