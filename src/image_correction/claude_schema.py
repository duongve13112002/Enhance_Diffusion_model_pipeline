"""Claude wire projection: local validators retain every omitted bound."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded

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
