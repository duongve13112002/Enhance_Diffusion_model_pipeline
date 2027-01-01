"""Translate the planner's wire grammar to OpenAI Structured Outputs."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .planner_wire_schema import EXCERPT_CHARACTER_PATTERN
from .requirement_ledger import LANGUAGE_TAG_PATTERN


def project_openai_planner_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make omission explicit and leave known unsupported constraints to the original schema."""
    result = schema.copy()
    kind = schema.get("type")
    if set(schema) == {"anyOf"}:
        return {"anyOf": [project_openai_planner_schema(branch) for branch in schema["anyOf"]]}
    if kind == "object":
        fields = schema["properties"]
        required = schema["required"]
        if len(set(required)) != len(required) or not set(required) <= fields.keys():
            raise ValueError("invalid planner required properties")
        properties = {}
        for name, child in fields.items():
            projected = project_openai_planner_schema(child)
            if name not in required:
                branches = projected.get("anyOf", [projected])
                projected = {"anyOf": [*branches, {"type": "null"}]}
            properties[name] = projected
        result.update(properties=properties, required=list(properties))
    elif kind == "array":
        result["items"] = project_openai_planner_schema(schema["items"])
    elif kind == "integer" and "enum" in schema:
        choices = schema["enum"]
        if (
            set(schema) != {"type", "enum"}
            or type(choices) is not list
            or not choices
            or any(type(value) is not int for value in choices)
            or len(set(choices)) != len(choices)
        ):
            raise ValueError("unreviewed planner integer enum")
        # Segment and image indices remain exact enums in the original validator.
        return {"type": kind, "minimum": min(choices), "maximum": max(choices)}
    elif kind == "string" and schema.get("pattern") in (
        EXCERPT_CHARACTER_PATTERN,
        LANGUAGE_TAG_PATTERN,
    ):
        del result["pattern"]
    return result


def merged_wire_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Project a merged-step reply schema; its own contract keeps every bound dropped here.

    Text lengths are not on the strict wire. They stay with the merged contract, so an overlong
    text is a refused reply that the step may repair, not a transport failure.
    """

    def relax(node: Any) -> Any:
        if isinstance(node, list):
            return [relax(item) for item in node]
        if not isinstance(node, dict):
            return node
        kept = {key: value for key, value in node.items() if key not in {"minLength", "maxLength"}}
        if kept.get("type") == "array" and "items" not in kept:
            # A reply to a request without concepts lists none; the strict wire names a type.
            kept["items"] = {"type": "string"}
        return {
            key: {name: relax(child) for name, child in value.items()}
            if key in {"properties", "$defs"}
            else relax(value)
            for key, value in kept.items()
            if not (key == "$defs" and not value)
        }

    return project_openai_planner_schema(relax(schema))


def planner_payload_from_wire(value: Any, schema: Mapping[str, Any]) -> Any:
    """Translate only the nulls that the projected schema introduced for optional keys."""
    from .reader_judges import _validate_reader_payload

    if "anyOf" in schema and isinstance(value, dict):
        for branch in schema["anyOf"]:
            normalized = planner_payload_from_wire(value, branch)
            try:
                _validate_reader_payload(normalized, branch)
            except ValueError:
                continue
            return normalized
    if schema.get("type") == "object" and isinstance(value, dict):
        fields = schema["properties"]
        required = schema["required"]
        return {
            name: planner_payload_from_wire(item, fields[name]) if name in fields else item
            for name, item in value.items()
            if item is not None or name in required or name not in fields
        }
    if schema.get("type") == "array" and isinstance(value, list):
        return [planner_payload_from_wire(item, schema.get("items", {})) for item in value]
    return value


def schema_measurements(schema: dict[str, Any]) -> dict[str, int]:
    """Count the expanded schema the SDK receives, from the root at depth one."""
    totals = {
        "properties": 0,
        "depth": 0,
        "enum_values": 0,
        "string_characters": 0,
        "large_enum_characters": 0,
    }

    def visit(node: dict[str, Any], depth: int) -> None:
        totals["depth"] = max(totals["depth"], depth)
        properties = node.get("properties", {})
        totals["properties"] += len(properties)
        totals["string_characters"] += sum(map(len, properties))
        choices = node.get("enum", [])
        characters = sum(len(value) for value in choices if isinstance(value, str))
        totals["enum_values"] += len(choices)
        totals["string_characters"] += characters
        if len(choices) > 250:
            totals["large_enum_characters"] = max(totals["large_enum_characters"], characters)
        if isinstance(node.get("const"), str):
            totals["string_characters"] += len(node["const"])
        for child in properties.values():
            visit(child, depth + 1)
        for child in node.get("anyOf", ()):
            visit(child, depth + 1)
        if "items" in node:
            visit(node["items"], depth + 1)

    visit(schema, 1)
    return totals
