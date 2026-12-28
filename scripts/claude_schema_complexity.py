"""Static complexity counter for the structured-output schemas the Claude route sends.

N069 records the documented limits of the Anthropic structured-output compiler: 24 optional
parameters and 16 union-typed parameters. The documentation does not say how a parameter is
counted for a nested ``anyOf``, so this module reports several readings side by side. Enum size,
nesting and bytes are descriptive metrics, not published ceilings. Pass the final wire schema to
measure what the provider compiles.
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
    # Local width of the largest object or object branch, independent of the total.
    max_optional_per_object: int
    # Properties (and array items) whose own schema is a union (``anyOf`` or a type list).
    union_valued_properties: int
    # Every ``anyOf`` node, wherever it sits, and the branches they hold together.
    any_of_nodes: int
    any_of_branches: int
    enum_values: int
    largest_enum: int
    const_nodes: int
    max_container_depth: int
    canonical_bytes: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def _is_union(node: Mapping[str, Any]) -> bool:
    return "anyOf" in node or isinstance(node.get("type"), list)


def measure(schema: Mapping[str, Any]) -> Complexity:
    per_occurrence = 0
    outside = 0
    max_optional_per_object = 0
    distinct: set[str] = set()
    union_properties = 0
    any_of_nodes = 0
    any_of_branches = 0
    enum_values = 0
    largest_enum = 0
    const_nodes = 0
    max_container_depth = 0

    def walk(node: object, *, in_union: bool, depth: int) -> None:
        nonlocal per_occurrence, outside, max_optional_per_object
        nonlocal union_properties, any_of_nodes, any_of_branches
        nonlocal enum_values, largest_enum, const_nodes, max_container_depth
        if not isinstance(node, Mapping):
            return
        if node.get("type") in ("object", "array"):
            depth += 1
            max_container_depth = max(max_container_depth, depth)
        if "enum" in node:
            size = len(node["enum"])
            enum_values += size
            largest_enum = max(largest_enum, size)
        const_nodes += int("const" in node)
        properties = node.get("properties")
        if isinstance(properties, Mapping):
            required = set(node.get("required", ()))
            max_optional_per_object = max(
                max_optional_per_object, len(properties.keys() - required)
            )
            for name, child in properties.items():
                if name not in required:
                    per_occurrence += 1
                    distinct.add(name)
                    if not in_union:
                        outside += 1
                if isinstance(child, Mapping) and _is_union(child):
                    union_properties += 1
                walk(child, in_union=in_union, depth=depth)
        items = node.get("items")
        if isinstance(items, Mapping):
            if _is_union(items):
                union_properties += 1
            walk(items, in_union=in_union, depth=depth)
        branches = node.get("anyOf")
        if isinstance(branches, list):
            any_of_nodes += 1
            any_of_branches += len(branches)
            for branch in branches:
                walk(branch, in_union=True, depth=depth)
        for key in ("allOf", "prefixItems"):
            group = node.get(key)
            if isinstance(group, list):
                for child in group:
                    walk(child, in_union=in_union, depth=depth)
        defs = node.get("$defs")
        if isinstance(defs, Mapping):
            for child in defs.values():
                walk(child, in_union=in_union, depth=depth)

    walk(schema, in_union=False, depth=0)
    return Complexity(
        optional_per_occurrence=per_occurrence,
        optional_distinct_names=len(distinct),
        optional_outside_unions=outside,
        max_optional_per_object=max_optional_per_object,
        union_valued_properties=union_properties,
        any_of_nodes=any_of_nodes,
        any_of_branches=any_of_branches,
        enum_values=enum_values,
        largest_enum=largest_enum,
        const_nodes=const_nodes,
        max_container_depth=max_container_depth,
        canonical_bytes=len(
            json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ),
    )
