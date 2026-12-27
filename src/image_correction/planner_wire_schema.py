"""Versioned, per-request JSON Schema for requirement-planner replies.

The schema is deliberately small so that a grammar-constrained local model can
satisfy it: providers return segment indices, kinds, verbatim excerpts and
optional zero-based entity references within the same reply.
The local ``RequirementPlannerPayload`` model and source binding remain the
final authority for every invariant a grammar cannot express.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Sequence
from typing import Any, Final, get_args

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.contracts import PlannerWireRevision
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    LANGUAGE_TAG_PATTERN,
    MAX_FIELD_COUNT_VALUE,
    MAX_FIELD_IMAGE_INDEX,
    MAX_LEDGER_REQUIREMENTS,
    MAX_PAYLOAD_LANGUAGES,
    NEGATION_INVENTORY_FIELDS,
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    CountBasisName,
    CountUnitName,
    NegativeTargetTag,
    PolarityName,
    RelationAnchorRole,
    RelationTypeName,
    contextual_role_branches,
    planner_payload_version,
)

# v5 (R-259) adds the required closed ``change_kind`` enum to every requirement item.
# v7 carries the two parallel v6 drafts: (F-REMOVAL) the optional boolean ``requested_edit`` on
# the dependent branch, which is the only one that admits a negative item (a reply that omits it
# means false), and (R-260) the optional root ``clarification`` object (absent or ``clear`` = the
# prompt is clear).
PLANNER_WIRE_SCHEMA_REVISION_V14 = "requirement-planner-wire-v14"
PLANNER_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v15"
# v16.1 splits the v16 row branches into the cells of the one role rule (each cell narrows ``kind``,
# ``change_kind`` and ``role``); the config value stays ``wire_revision: v16`` and the validator is
# unchanged. The label keeps a report made under the full seven-role enum distinguishable.
CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v16.1"
ANCHOR_ROLE_PLANNER_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v15.1"
CONTEXTUAL_ANCHOR_ROLE_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v16.2"
# Historical language-field revisions: v8 added optional flat scalars
# (LMF-1 run 1: the hosted provider accepted it, but its structured-output projection drops
# ``minLength``/``minimum``, so a model could fill an optional quote with ``""`` or the image index
# with ``0``). v9 tried to make that unrepresentable with 24 item branches; the provider refused it
# twice (50 optional parameters against a limit of 24, then "compiled grammar is too large": parts
# 5c and 5d), so v9 never ran. v10 is the flat item again with the additions that cost the provider
# nothing: ``polarity`` required, ``image_index`` an integer ``enum`` (0 cannot be written),
# ``requested_edit`` required on the dependent branch, ``plain_noun_phrase`` only on the
# independent one, and a root ``language`` with ``minItems: 1``. An empty quote can still be
# written; the local validator refuses it at its exact path and the field repair (part 5) asks
# again once. A count of 0 is a valid reading that never attests equality (``count_status``).
PLANNER_WIRE_SCHEMA_REVISION_V10 = "requirement-planner-wire-v10"
# v11 (T-LANG-MODEL-FIRST G2h) is v10 plus the optional ``count_noun_quote``: the thing a number
# counts, as the item's own verbatim quote. The planner call projects it; the merged call stays on
# v10 until its own revision (a v10 reading has no noun quote and keeps the ENTITY-text binding).
PLANNER_WIRE_SCHEMA_REVISION_V11 = "requirement-planner-wire-v11"
# v12 (T-LANG-MODEL-FIRST G7b) is v11 plus, on the dependent branch only (a RELATION is a dependent
# kind), the optional ``relation_type`` (closed enum) and ``relation_anchor`` (the entity item the
# relation hangs on, an index inside ``depends_on``): 12 optional parameters on that branch, 24 in
# all (v10 counts 20, v11 22), which is the provider's limit itself (N069); the counter is
# ``scripts/claude_schema_complexity.py`` and a test pins the number.
PLANNER_WIRE_SCHEMA_REVISION_V12 = "requirement-planner-wire-v12"


PLANNER_WIRE_SCHEMA_REVISION_V13 = "requirement-planner-wire-v13"
# All current projections require model completeness and per-obligation atomicity.
# Legacy revisions remain historical identifiers, never evidence of the current contract.


def planner_wire_schema_revision(
    language_fields: bool,
    *,
    count_noun: bool = False,
    relation: bool = False,
    wire_revision: PlannerWireRevision = "v15",
    anchor_roles: bool = False,
) -> str:
    """The wire revision a request with (or without) the language fields is projected under."""

    if anchor_roles:
        return (
            CONTEXTUAL_ANCHOR_ROLE_WIRE_SCHEMA_REVISION
            if wire_revision == "v16"
            else ANCHOR_ROLE_PLANNER_WIRE_SCHEMA_REVISION
        )
    return (
        CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION
        if wire_revision == "v16"
        else PLANNER_WIRE_SCHEMA_REVISION
    )


# Protocol-bound extension of the v15 and v16 generation row. Payload versions stay 5 and 6.
NEGATION_WIRE_SUFFIX: Final = ".generation-negations-3"


def require_negation_inventories(schema: dict[str, Any]) -> None:
    """Keep the inventory flat and omit the unreachable generation selector item shape."""
    root = schema["properties"]
    # An inventory job has no source to select. Even if the provider omits maxItems,
    # the local decoder refuses string selector items and the binder checks emptiness.
    root["source_selectors"] = {"type": "array", "items": {"type": "string"}, "maxItems": 0}
    complete, count, quotes = NEGATION_INVENTORY_FIELDS
    items = root["requirements"]["items"]
    for branch in items["anyOf"]:
        properties = branch["properties"]
        # Each role branch would otherwise compile a large ordinal enum alongside the inventory.
        # The local reply model still enforces the integer type and exact ordinal range.
        properties["image_index"].pop("enum")
        del properties["negation_quote"]
        properties[complete] = {"type": "boolean"}
        properties[count] = {"type": "integer"}
        properties[quotes] = {"type": "array", "items": {"type": "string"}}
        branch["required"].extend(NEGATION_INVENTORY_FIELDS)
    if "role" in items["anyOf"][0]["properties"]:
        items["anyOf"] = _coalesce_inventory_role_cells(items["anyOf"])


def _coalesce_inventory_role_cells(branches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join cells that differ only by kind, preserving their exact union of rows."""
    by_shape: dict[bytes, dict[str, Any]] = {}
    for branch in branches:
        properties = branch["properties"]
        shape = {**branch, "properties": {**properties, "kind": {"type": "string"}}}
        first = by_shape.setdefault(_canonical_bytes(shape), branch)
        if first is not branch:
            kinds = first["properties"]["kind"]["enum"]
            kinds[:] = dict.fromkeys([*kinds, *properties["kind"]["enum"]])
    return list(by_shape.values())


def require_generation_count_scopes(schema: dict[str, Any]) -> None:
    """Carry the same closed count-scope declarations in each requirement branch."""
    for branch in schema["properties"]["requirements"]["items"]["anyOf"]:
        branch["properties"]["count_scope"] = {
            "type": "string",
            "enum": ["main_subject", "whole_scene", "unresolved", "inapplicable"],
        }
        branch["required"].append("count_scope")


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
EXCERPT_CHARACTER_PATTERN = r"^[\s\S]+$"


def excerpt_character_pattern(texts: Sequence[str]) -> str:
    """No lexical alphabet gate: JSON syntax and exact NFC binding validate model quotes."""

    return EXCERPT_CHARACTER_PATTERN


def _language_field_properties(
    excerpt: dict[str, Any],
    *,
    dependent: bool,
    count_noun: bool = False,
    relation: bool = False,
) -> dict[str, Any]:
    """The flat scalar language properties of wire-v10 (no nested union, no new construct).

    Quotes reuse the excerpt character pattern (a quote is verbatim segment text); the local
    ``language_fields`` check stays the authority on every relation a grammar cannot express.
    ``image_index`` is an integer ``enum``, not a ``minimum``: an enum survives the provider
    projection, so 0 cannot be written. ``plain_noun_phrase`` is asked "on an entity", so only the
    independent kinds carry it (absent means not stated; locally ``None`` and ``false`` read the
    same).
    """

    properties: dict[str, Any] = {
        "polarity": {"type": "string", "enum": list(get_args(PolarityName))},
        "negation_quote": dict(excerpt),
        "count_basis": {"type": "string", "enum": list(get_args(CountBasisName))},
        "count_value": {"type": "integer", "minimum": 0, "maximum": MAX_FIELD_COUNT_VALUE},
        "count_value_high": {"type": "integer", "minimum": 0, "maximum": MAX_FIELD_COUNT_VALUE},
        "count_unit": {"type": "string", "enum": list(get_args(CountUnitName))},
        "count_quote": dict(excerpt),
        "image_index": {"type": "integer", "enum": list(range(1, MAX_FIELD_IMAGE_INDEX + 1))},
        "image_index_quote": dict(excerpt),
    }
    if count_noun:
        properties["count_noun_quote"] = dict(excerpt)
    if not dependent:
        properties["plain_noun_phrase"] = {"type": "boolean"}
    elif relation:
        # Bounds like ``depends_on`` items; the local check stays the authority on the position.
        properties["relation_type"] = {"type": "string", "enum": list(get_args(RelationTypeName))}
        properties["relation_anchor"] = {
            "type": "integer",
            "minimum": 0,
            "maximum": MAX_LEDGER_REQUIREMENTS - 1,
        }
    return properties


# n7fix6: a generation job has no source image, so nothing can be removed or replaced and no source
# selector can locate anything. The offer for such a job drops these two change kinds; the
# validator is unchanged and stays the authority on a reply that names one anyway.
SOURCE_EDIT_CHANGE_KINDS: Final = frozenset({ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE})


def offered_change_kinds(*, edit_instruction: bool) -> tuple[ChangeKind, ...]:
    """The change kinds a request's wire schema offers (every kind for an edit job)."""

    return tuple(
        kind for kind in ChangeKind if edit_instruction or kind not in SOURCE_EDIT_CHANGE_KINDS
    )


def project_planner_requirement_item_schema(
    segment: dict[str, Any],
    excerpt: dict[str, Any],
    *,
    language_fields: bool = False,
    count_noun: bool = False,
    relation: bool = False,
    edit_instruction: bool = True,
) -> dict[str, Any]:
    """Project the existing binding-kind invariant into disjoint grammar branches.

    ``language_fields`` adds the wire-v10 properties and makes ``polarity`` required (and, on the
    dependent branch, ``requested_edit``). Both modes require typed negative scope on dependent
    items. Each
    branch holds 9 optional properties (20 with the two root ones); the provider refuses a schema
    with more than 24 optional parameters counted once per branch (part 5c) and a compiled grammar
    that is too large (part 5d), which is why the item is not split further. ``count_noun`` adds
    the wire-v11 ``count_noun_quote`` (10 per branch, 21 in all); ``relation`` adds the wire-v12
    ``relation_type`` and ``relation_anchor`` to the dependent branch only (12 there, 24 in all,
    the provider's limit).
    """

    branches = []
    for dependent in (False, True):
        # Keep excerpt before kind in each branch for the small-model grammar.
        properties = {
            "segment": segment,
            "atomic": {"type": "boolean"},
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
            "change_kind": {
                "type": "string",
                "enum": [
                    kind.value for kind in offered_change_kinds(edit_instruction=edit_instruction)
                ],
            },
        }
        required = ["segment", "excerpt", "kind", "change_kind", "atomic"]
        if dependent:
            # v7: optional on purpose, omitted means false, so a model that never removes anything
            # cannot be forced to emit it; the local ledger refuses it on any kind but negative or
            # event (decision 561: on an event it is the edit command). v10 requires it: the
            # provider counts every optional property. Wire v13 now requires explicit
            # ``depends_on`` (including []); missing participants are never inferred.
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
            properties["covered_by"] = {
                "type": "array",
                "maxItems": MAX_LEDGER_REQUIREMENTS,
                "items": {"type": "integer", "minimum": 0, "maximum": MAX_LEDGER_REQUIREMENTS - 1},
            }
            properties["negative_target"] = {
                "anyOf": [
                    {"type": "integer", "minimum": 0, "maximum": MAX_LEDGER_REQUIREMENTS - 1},
                    {"type": "string", "enum": list(get_args(NegativeTargetTag))},
                ]
            }
            required.extend(("depends_on", "negative_target"))
            if language_fields:
                required.append("requested_edit")
        if language_fields:
            properties.update(
                _language_field_properties(
                    excerpt, dependent=dependent, count_noun=count_noun, relation=relation
                )
            )
            # The polarity is the one field every item owes; the rest follow the item's kind.
            required.append("polarity")
        branches.append(
            {
                "type": "object",
                "additionalProperties": False,
                "required": required,
                "properties": properties,
            }
        )
    # b10883's Python and C++ converters implement anyOf as a grammar union.
    # The kind enums are disjoint; no branch can admit entity/global bindings. (Wire v16.1 later
    # splits each branch by role cell: the kind and change-kind pairs stay disjoint.)
    return {"anyOf": branches}


def project_requirement_planner_wire_schema(
    segment_indices: Sequence[int],
    excerpt_pattern: str,
    *,
    language_fields: bool = False,
    count_noun: bool = False,
    relation: bool = False,
    wire_revision: PlannerWireRevision = "v15",
    edit_instruction: bool = True,
    anchor_roles: bool = False,
) -> dict[str, Any]:
    """Return the reply schema that admits only the given untyped segment indices.

    Wire v15 carries coverage, atomicity, typed negation and source selectors in every mode.
    The configured language-field mode controls additional semantic fields. A job that is not an
    edit (``edit_instruction`` false: no source image) is offered neither the source-edit change
    kinds nor a source selector (``source_selectors`` stays a required, empty array).
    """

    if not isinstance(excerpt_pattern, str) or not excerpt_pattern:
        raise ValueError("planner wire schema requires an excerpt character pattern")
    if excerpt_pattern != EXCERPT_CHARACTER_PATTERN:
        raise ValueError("planner quote patterns may not filter source characters")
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
        "required": [
            "contract_version",
            "stage",
            "requirements",
            "non_visual",
            "coverage_complete",
            "source_selectors",
        ],
        "properties": {
            "coverage_complete": {"type": "boolean"},
            "contract_version": {"type": "string", "const": PLANNER_PAYLOAD_CONTRACT_VERSION},
            "stage": {"type": "string", "const": "requirement_planning"},
            "requirements": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_LEDGER_REQUIREMENTS,
                "items": project_planner_requirement_item_schema(
                    segment,
                    excerpt,
                    language_fields=language_fields,
                    count_noun=count_noun,
                    relation=relation,
                    edit_instruction=edit_instruction,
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
            "source_selectors": project_source_selectors_schema(
                segment, excerpt, edit_instruction=edit_instruction
            ),
            "clarification": {
                "type": "object",
                "additionalProperties": False,
                "required": ["interpretation", "question"],
                "properties": {
                    "interpretation": {"type": "string", "enum": ["clear", "usable", "none"]},
                    # ``minLength`` mirrors ``PlannerClarification.question`` (min_length 1): an
                    # empty question is unrepresentable for a grammar that reads it and visible
                    # in a prompt-only schema (b1fix C1); a clear prompt omits the object or sets
                    # ``interpretation`` to ``"clear"``. The upper bound and character classes stay
                    # enforced locally.
                    "question": {"type": "string", "minLength": 1},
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
    if wire_revision == "v16":
        properties = schema["properties"]
        properties["contract_version"]["const"] = planner_payload_version(wire_revision)
        for array in ("requirements", "non_visual", "source_selectors"):
            items = properties[array]["items"]
            if array == "requirements":
                items["anyOf"] = _role_branches(items["anyOf"], edit_instruction=edit_instruction)
            for branch in items.get("anyOf", (items,)):
                _add_context_properties(branch)
                if array == "requirements":
                    branch["required"].append("role")
                    if "depends_on" in branch["properties"] and not language_fields:
                        count_fields = _language_field_properties(
                            excerpt, dependent=True, count_noun=True
                        )
                        branch["properties"].update(
                            {
                                key: value
                                for key, value in count_fields.items()
                                if key.startswith("count_") and key != "count_value_high"
                            }
                        )
    if anchor_roles:
        if not (edit_instruction and language_fields and relation):
            raise ValueError("anchor roles require checked edit relations")
        for branch in schema["properties"]["requirements"]["items"]["anyOf"]:
            properties = branch["properties"]
            if RequirementKind.RELATION.value in properties["kind"]["enum"]:
                properties["relation_anchor_role"] = {
                    "type": "string",
                    "enum": list(get_args(RelationAnchorRole)),
                }
    return schema


def _role_branches(
    branches: Sequence[dict[str, Any]], *, edit_instruction: bool = True
) -> list[dict[str, Any]]:
    """Split each family branch into the cells of the one role rule (wire v16.1).

    Each cell narrows ``kind``, ``change_kind`` and ``role`` to the values the validator accepts
    together, so a model that reads the schema cannot offer ``negative`` on an entity row or
    ``retained`` on an ``object_add`` entity. The rule is ``role_rule``; the cells are its
    partition, never a second table. The local validator stays the authority on every value.
    A job that is not an edit keeps only the change kinds it is offered; a cell left with none
    (a counted removal, a swap) is not offered.
    """
    offered = set(offered_change_kinds(edit_instruction=edit_instruction))
    cells: list[dict[str, Any]] = []
    for branch in branches:
        dependent = "depends_on" in branch["properties"]
        planned = contextual_role_branches(dependent=dependent)
        if {kind.value for cell in planned for kind in cell.kinds} != set(
            branch["properties"]["kind"]["enum"]
        ):
            raise ValueError("planner role cells must cover exactly the branch kinds")
        for cell in planned:
            change_kinds = [kind for kind in cell.change_kinds if kind in offered]
            if not change_kinds:
                continue
            narrowed = copy.deepcopy(branch)
            properties = narrowed["properties"]
            properties["kind"]["enum"] = [kind.value for kind in cell.kinds]
            properties["change_kind"]["enum"] = [kind.value for kind in change_kinds]
            properties["role"] = {"type": "string", "enum": list(cell.roles)}
            cells.append(narrowed)
    return cells


def _add_context_properties(row: dict[str, Any]) -> None:
    for name in ("left_context", "right_context"):
        row["properties"][name] = {"type": "string"}
        row["required"].append(name)


def project_source_selectors_schema(
    segment: dict[str, Any], excerpt: dict[str, Any], *, edit_instruction: bool = True
) -> dict[str, Any]:
    """A required array with closed, all-required rows keeps the hosted optional budget.

    A job without a source image has nothing to locate: its array holds no row (``maxItems`` 0).
    """
    index = {"type": "integer", "minimum": 0, "maximum": MAX_LEDGER_REQUIREMENTS - 1}
    properties = {
        "segment": segment,
        "excerpt": excerpt,
        "edit_carrier": index,
        "source_target": index,
        "retained_anchors": {"type": "array", "items": index, "maxItems": MAX_LEDGER_REQUIREMENTS},
    }
    return {
        "type": "array",
        "maxItems": MAX_LEDGER_REQUIREMENTS if edit_instruction else 0,
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": list(properties),
            "properties": properties,
        },
    }


def requirement_planner_wire_schema_sha256(
    schema: dict[str, Any], *, revision: str = PLANNER_WIRE_SCHEMA_REVISION
) -> str:
    """Bind the protocol revision and exact canonical schema, without request data."""

    return hashlib.sha256(revision.encode("ascii") + b"\n" + _canonical_bytes(schema)).hexdigest()
