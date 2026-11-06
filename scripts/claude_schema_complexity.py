"""Static complexity counter for the structured-output schemas the Claude route sends.

N069 records the documented limits of the Anthropic structured-output compiler: 24 optional
parameters and 16 union-typed parameters. The documentation does not say how a parameter is
counted for a nested ``anyOf``, so this module reports every plausible reading side by side and
makes no claim about which one the provider uses; the diagnostic in the task file
(``tasks/R3_LANG_MODEL_FIRST_TASK.md``, part 5c) states which reading the provider's own message
confirmed. It reads the projected schema (``project_claude_response_schema``), the exact bytes the
provider compiles, and calls nothing.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

# Protocol-bound: the limits N069 quotes from the structured-output documentation.
DOCUMENTED_OPTIONAL_LIMIT = 24
DOCUMENTED_UNION_LIMIT = 16


@dataclass(frozen=True)
class Complexity:
    # Every ``properties`` entry that is not in its object's ``required``, counted once per
    # place it occurs (a property repeated in N ``anyOf`` branches counts N times).
    optional_per_occurrence: int
    # The same, counted once per distinct property name.
    optional_distinct_names: int
    # The same, counting only objects that are not inside an ``anyOf`` branch.
    optional_outside_unions: int
    # Properties (and array items) whose own schema is a union (``anyOf`` or a type list).
    union_valued_properties: int
    # Every ``anyOf`` node, wherever it sits, and the branches they hold together.
    any_of_nodes: int
    any_of_branches: int
    canonical_bytes: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def _is_union(node: Mapping[str, Any]) -> bool:
    return "anyOf" in node or isinstance(node.get("type"), list)


def measure(schema: Mapping[str, Any]) -> Complexity:
    per_occurrence = 0
    outside = 0
    distinct: set[str] = set()
    union_properties = 0
    any_of_nodes = 0
    any_of_branches = 0

    def walk(node: object, *, in_union: bool) -> None:
        nonlocal per_occurrence, outside, union_properties, any_of_nodes, any_of_branches
        if not isinstance(node, Mapping):
            return
        properties = node.get("properties")
        if isinstance(properties, Mapping):
            required = set(node.get("required", ()))
            for name, child in properties.items():
                if name not in required:
                    per_occurrence += 1
                    distinct.add(name)
                    if not in_union:
                        outside += 1
                if isinstance(child, Mapping) and _is_union(child):
                    union_properties += 1
                walk(child, in_union=in_union)
        items = node.get("items")
        if isinstance(items, Mapping):
            if _is_union(items):
                union_properties += 1
            walk(items, in_union=in_union)
        branches = node.get("anyOf")
        if isinstance(branches, list):
            any_of_nodes += 1
            any_of_branches += len(branches)
            for branch in branches:
                walk(branch, in_union=True)
        for key in ("allOf", "prefixItems"):
            group = node.get(key)
            if isinstance(group, list):
                for child in group:
                    walk(child, in_union=in_union)
        defs = node.get("$defs")
        if isinstance(defs, Mapping):
            for child in defs.values():
                walk(child, in_union=in_union)

    walk(schema, in_union=False)
    return Complexity(
        optional_per_occurrence=per_occurrence,
        optional_distinct_names=len(distinct),
        optional_outside_unions=outside,
        union_valued_properties=union_properties,
        any_of_nodes=any_of_nodes,
        any_of_branches=any_of_branches,
        canonical_bytes=len(
            json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ),
    )
