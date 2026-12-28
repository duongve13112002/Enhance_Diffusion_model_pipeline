"""Claude wire projection: local validators retain every omitted bound."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError
from pydantic_core import InitErrorDetails

from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded

# Protocol-bound: the title of the refusal ``validate_claude_planner_branches`` raises.
_BRANCH_SHAPE_TITLE = "Claude v16 reply violates requirement branch shape"

# Protocol-bound: Anthropic structured-output limits (N069 Q3).
CLAUDE_MAX_OPTIONAL_PARAMETERS = 24
CLAUDE_MAX_UNION_PARAMETERS = 16

# Protocol-bound: N069 structured-output documented subset. maxItems is unconfirmed.
_LOCAL_ONLY = frozenset(
    {
        "maximum",
        "minimum",
        "exclusiveMaximum",
        "exclusiveMinimum",
        "multipleOf",
        "maxItems",
        "minLength",
        "maxLength",
        "pattern",
        "default",
        "title",
        "discriminator",
    }
)
_ALLOWED = frozenset(
    {
        "type",
        "enum",
        "const",
        "description",
        "required",
        "additionalProperties",
        "properties",
        "items",
        "$ref",
        "$defs",
        "anyOf",
        "allOf",
        "minItems",
        "prefixItems",
    }
)


def project_claude_response_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve enums, consts, required fields and binding branches; omit API bounds.

    Property names and enum/const data are opaque, so a property named minimum or
    a literal negative/quantity requirement cannot be deleted as a schema keyword.
    Unknown constructs refuse instead of silently broadening semantics.
    """
    raw = json.dumps(deep_thaw(schema), ensure_ascii=False, allow_nan=False)
    tree = loads_bounded(raw, max_depth=MAX_REQUEST_JSON_DEPTH)

    def project(node: object) -> dict[str, Any]:
        if not isinstance(node, dict):
            raise ValueError("Claude schema node must be an object")
        result: dict[str, Any] = {}
        for key, value in node.items():
            if key in _LOCAL_ONLY:
                continue
            if key not in _ALLOWED:
                raise ValueError("Claude schema contains an unsupported construct")
            if key in {"properties", "$defs"}:
                if not isinstance(value, dict):
                    raise ValueError("Claude schema map must be an object")
                result[key] = {name: project(child) for name, child in value.items()}
            elif key == "prefixItems":
                if not isinstance(value, list) or not value:
                    raise ValueError("Claude tuple schema must have items")
                children = [project(child) for child in value]
                result["items"] = (
                    children[0]
                    if all(child == children[0] for child in children)
                    else {"anyOf": children}
                )
            elif key == "items":
                result[key] = project(value)
            elif key in {"anyOf", "allOf"}:
                if not isinstance(value, list) or not value:
                    raise ValueError("Claude schema branches must be nonempty")
                result[key] = [project(child) for child in value]
            elif key == "minItems" and value not in (0, 1):
                continue
            elif key == "additionalProperties":
                if value is not False:
                    raise ValueError("Claude schema requires closed objects")
                result[key] = False
            else:
                result[key] = value
        if result.get("type") == "object":
            result.setdefault("additionalProperties", False)
        return result

    return project(tree)


def _planner_branches(schema: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    return tuple(schema["properties"]["requirements"]["items"]["anyOf"])


def validate_claude_schema_budget(
    schema: Mapping[str, Any], *, max_optional_parameters_per_object: int
) -> None:
    """Enforce Anthropic's request limits and the profile's per-object budget."""
    optional = 0
    unions = 0
    largest_optional_group = 0

    def count(node: Mapping[str, Any], *, parameter: bool = False) -> None:
        nonlocal optional, unions, largest_optional_group
        if parameter and ("anyOf" in node or isinstance(node.get("type"), list)):
            unions += 1
        properties = node.get("properties", {})
        object_optional = len(properties.keys() - set(node.get("required", ())))
        optional += object_optional
        largest_optional_group = max(largest_optional_group, object_optional)
        for child in properties.values():
            count(child, parameter=True)
        if "items" in node:
            count(node["items"], parameter=True)
        for keyword in ("anyOf", "allOf"):
            for child in node.get(keyword, ()):
                count(child)
        for child in node.get("$defs", {}).values():
            count(child)

    count(schema)
    if optional > CLAUDE_MAX_OPTIONAL_PARAMETERS:
        raise ValueError("Claude structured output exceeds the optional parameter limit")
    if unions > CLAUDE_MAX_UNION_PARAMETERS:
        raise ValueError("Claude structured output exceeds the union parameter limit")
    if largest_optional_group > max_optional_parameters_per_object:
        raise ValueError(
            "Claude structured output exceeds the per-object optional parameter budget"
        )


def _compact_planner_kind_family(branches: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Combine role cells within a family without making its required fields optional."""
    properties: dict[str, Any] = {}
    # The closed enums a wire v16.1 role cell narrows; the compact row offers their union.
    unions: dict[str, list[str]] = {"kind": [], "change_kind": []}
    if "role" in branches[0]["properties"]:
        unions["role"] = []
    pairs: set[tuple[str, str]] = set()
    required = set(branches[0]["required"])
    for branch in branches:
        if set(branch) != {"type", "additionalProperties", "properties", "required"}:
            raise ValueError("unexpected v16 planner branch shape")
        branch_properties = branch["properties"]
        for name in unions:
            enum = branch_properties[name]
            if set(enum) != {"type", "enum"} or enum["type"] != "string":
                raise ValueError(f"unexpected v16 planner {name} schema")
        branch_pairs = {
            (kind, change_kind)
            for kind in branch_properties["kind"]["enum"]
            for change_kind in branch_properties["change_kind"]["enum"]
        }
        if pairs & branch_pairs:
            raise ValueError("v16 planner kinds must select disjoint branches")
        pairs |= branch_pairs
        required.intersection_update(branch["required"])
        for name, child in branch_properties.items():
            previous = properties.setdefault(name, child)
            if name in unions:
                unions[name].extend(value for value in child["enum"] if value not in unions[name])
            elif previous != child:
                raise ValueError("v16 planner branches disagree on a shared field")
    for name, values in unions.items():
        properties[name] = {"type": "string", "enum": values}
    if "image_index" in properties:
        # The prompt and payload validator still constrain the image ordinal. Keep the
        # optional number in the wire grammar without enumerating every possible ordinal.
        properties["image_index"] = {"type": "integer"}
    # Anchor roles add one optional to the dependent family. Null is already accepted
    # by the local coverage validator and means no coverage declaration.
    if "relation_anchor_role" in properties:
        properties["covered_by"] = {
            "anyOf": [properties["covered_by"], {"type": "null"}],
            "description": "Use null unless this is a flagged command event.",
        }
        required.add("covered_by")
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": [name for name in properties if name in required],
    }


def compact_claude_planner_schema(projected: dict[str, Any]) -> None:
    """Keep two closed planner row families and merge role alternatives within each."""
    branches = _planner_branches(projected)
    independent = [branch for branch in branches if "depends_on" not in branch["properties"]]
    dependent = [branch for branch in branches if "depends_on" in branch["properties"]]
    if not independent or not dependent:
        raise ValueError("Claude planner needs both binding-kind families")
    rows = [_compact_planner_kind_family(family) for family in (independent, dependent)]
    if set(rows[0]["properties"]["kind"]["enum"]) & set(rows[1]["properties"]["kind"]["enum"]):
        raise ValueError("Claude planner binding-kind families must be disjoint")
    projected["properties"]["requirements"]["items"] = {"anyOf": rows}


def simplify_claude_v16_planner_schema(projected: dict[str, Any]) -> None:
    """Keep literal constraints needed to identify the root contract and row family.

    The root constants identify the binding version and stage. Disjoint kind
    enums keep the two row families separate. Other literal domains stay local.
    """
    compact_claude_planner_schema(projected)
    pinned = {
        name: child["const"]
        for name, child in projected.get("properties", {}).items()
        if "const" in child and isinstance(child.get("type"), str)
    }
    row_kinds = [
        (row["properties"]["kind"], row["properties"]["kind"]["enum"])
        for row in projected["properties"]["requirements"]["items"]["anyOf"]
    ]

    def drop_literals(node: dict[str, Any]) -> None:
        # Literal alternatives add compiler work even below the published parameter counts.
        # Removing them from typed nodes preserves every value from the full prompt schema.
        if isinstance(node.get("type"), str):
            node.pop("enum", None)
            node.pop("const", None)
        for key in ("properties", "$defs"):
            for child in node.get(key, {}).values():
                drop_literals(child)
        if "items" in node:
            drop_literals(node["items"])
        for key in ("anyOf", "allOf"):
            for child in node.get(key, ()):
                drop_literals(child)

    drop_literals(projected)
    for name, value in pinned.items():
        projected["properties"][name]["const"] = value
    for schema, kinds in row_kinds:
        schema["enum"] = kinds


def validate_claude_planner_branches(schema: Mapping[str, Any], payload: Mapping[str, Any]) -> None:
    """Enforce the kind-specific required and allowed fields removed from the grammar."""
    branches_by_kind = {
        kind: branch
        for branch in _planner_branches(schema)
        for kind in branch["properties"]["kind"]["enum"]
    }
    faults: list[InitErrorDetails] = []
    for index, row in enumerate(payload["requirements"]):
        where = ("requirements", index)
        branch = branches_by_kind.get(row["kind"])
        if branch is None:
            expected = ", ".join(repr(kind) for kind in sorted(branches_by_kind))
            faults.append(
                {
                    "type": "literal_error",
                    "loc": (*where, "kind"),
                    "input": None,
                    "ctx": {"expected": expected},
                }
            )
            continue
        # Field-level faults, so the refusal carries the repairable labels of any other bad row.
        faults.extend(
            {"type": "missing", "loc": (*where, name), "input": None}
            for name in sorted(set(branch["required"]) - row.keys())
        )
        faults.extend(
            {"type": "extra_forbidden", "loc": (*where, name), "input": None}
            for name in sorted(row.keys() - branch["properties"].keys())
        )
    if faults:
        raise ValidationError.from_exception_data(_BRANCH_SHAPE_TITLE, faults)
