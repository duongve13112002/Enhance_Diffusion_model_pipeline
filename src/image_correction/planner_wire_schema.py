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
from typing import Any

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    MAX_LEDGER_REQUIREMENTS,
    PLANNER_PAYLOAD_CONTRACT_VERSION,
)

# v5 (R-259) adds the required closed ``change_kind`` enum to every requirement item.
# v7 carries the two parallel v6 drafts: (F-REMOVAL) the optional boolean ``requested_edit`` on
# the dependent branch, which is the only one that admits a negative item (a reply that omits it
# means false), and (R-260) the optional root ``clarification`` object (absent = the prompt is
# clear).
PLANNER_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v7"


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


def project_planner_requirement_item_schema(
    segment: dict[str, Any], excerpt: dict[str, Any]
) -> dict[str, Any]:
    """Project the existing binding-kind invariant into disjoint grammar branches."""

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
        branches.append(
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["segment", "excerpt", "kind", "change_kind"],
                "properties": properties,
            }
        )
    # b10883's Python and C++ converters implement anyOf as a grammar union.
    # The kind enums are disjoint; no branch can admit entity/global bindings.
    return {"anyOf": branches}


def project_requirement_planner_wire_schema(
    segment_indices: Sequence[int],
    excerpt_pattern: str,
) -> dict[str, Any]:
    """Return the reply schema that admits only the given untyped segment indices."""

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
                "items": project_planner_requirement_item_schema(segment, excerpt),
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
    return schema


def requirement_planner_wire_schema_sha256(schema: dict[str, Any]) -> str:
    """Bind the protocol revision and exact canonical schema, without request data."""

    return hashlib.sha256(
        PLANNER_WIRE_SCHEMA_REVISION.encode("ascii") + b"\n" + _canonical_bytes(schema)
    ).hexdigest()
