"""Fixed-label, in-memory classification of failed planner responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from image_correction.qwen_client import (
    JsonStructureError,
    QwenClientError,
    parse_single_json_object,
)
from image_correction.requirement_ledger import PlannerSchemaCode, RequirementPlannerPayload

PlannerSchemaCategory = Literal["json_structure", "payload_validation"]
_KNOWN_FIELD_ERROR_TYPES = frozenset(
    {
        "bool_type",
        "enum",
        "greater_than_equal",
        "int_type",
        "literal_error",
        "string_pattern_mismatch",
        "string_too_long",
        "string_too_short",
        "string_type",
        "too_long",
        "tuple_type",
    }
)
_SAFE_FIELDS = frozenset(
    {
        "contract_version",
        "stage",
        "requirements",
        "kind",
        "text",
        "source_excerpt",
        "source_start",
        "source_end",
        "source_locator",
        "depends_on_indices",
        "coverage_complete",
        "unresolved_reasons",
        "segment",
        "excerpt",
        "non_visual",
        "depends_on",
        "clarification",
        "interpretation",
        "question",
    }
)
_ROOT_CODES: dict[str, PlannerSchemaCode] = {
    "planner_binding_version": "binding_version",
    "planner_binding_duplicate": "binding_duplicate",
    "planner_binding_self": "binding_self",
    "planner_binding_range": "binding_range",
    "planner_binding_cycle": "binding_cycle",
    "planner_binding_kind": "binding_kind",
    "planner_binding_target_kind": "binding_target_kind",
    "planner_binding_segment": "binding_segment",
    "planner_duplicate_unresolved_reason": "duplicate_unresolved_reason",
    "planner_complete_without_requirements": "complete_without_requirements",
    "planner_complete_with_unresolved_reasons": "complete_with_unresolved_reasons",
    "planner_incomplete_without_reason": "incomplete_without_reason",
    "planner_self_dependency": "self_dependency",
    "planner_dependency_out_of_range": "dependency_out_of_range",
}


@dataclass(frozen=True, slots=True)
class PlannerSchemaClassification:
    category: PlannerSchemaCategory
    locations: tuple[str, ...]
    codes: tuple[PlannerSchemaCode, ...] = ()


def schema_evidence_fields(
    classification: PlannerSchemaClassification | None,
) -> dict[str, Any]:
    """``PlannerAttemptEvidence`` keyword fields for a classification (none when absent)."""

    if classification is None:
        return {}
    return {
        "schema_error_category": classification.category,
        "schema_error_locations": classification.locations,
        "schema_error_codes": classification.codes,
    }


def _fixed_error_code(error_type: object, location: tuple[object, ...]) -> PlannerSchemaCode:
    if not location and isinstance(error_type, str) and error_type in _ROOT_CODES:
        return _ROOT_CODES[error_type]
    if (
        isinstance(error_type, str)
        and len(location) == 2
        and location[0] == "unresolved_reasons"
        and isinstance(location[1], int)
    ):
        if error_type == "string_pattern_mismatch":
            return "reason_pattern_invalid"
        if error_type in {"string_too_long", "string_too_short"}:
            return "reason_length_invalid"
        if error_type == "string_type":
            return "reason_type_invalid"
    if error_type == "model_type" and len(location) == 2 and location[0] == "requirements":
        return "item_non_object"
    if error_type == "planner_source_offset_pair":
        return "source_offset_pair"
    if error_type == "planner_source_offset_order":
        return "source_offset_order"
    if error_type == "planner_duplicate_dependency_index":
        return "duplicate_dependency_index"
    if error_type == "missing":
        return "field_missing"
    if error_type == "extra_forbidden":
        return "field_extra"
    if isinstance(error_type, str) and error_type in _KNOWN_FIELD_ERROR_TYPES:
        return "field_invalid"
    return "other_validation"


def classify_failed_planner_text(
    content: str, max_response_bytes: int
) -> PlannerSchemaClassification:
    """Classify without returning raw content or arbitrary validation details."""

    try:
        parsed = parse_single_json_object(content, max_response_bytes)
    except JsonStructureError:
        return PlannerSchemaClassification("json_structure", ())
    except QwenClientError as error:
        raise ValueError("planner response cannot be classified") from error
    try:
        RequirementPlannerPayload.model_validate(parsed)
    except ValidationError as error:
        return classify_planner_validation_error(error)
    raise ValueError("planner response is valid and cannot be classified as a schema failure")


def classify_planner_validation_error(error: ValidationError) -> PlannerSchemaClassification:
    """Fixed labels of a payload validation failure; never the input, a message or a value.

    Shared by the local path (which re-validates the stored text) and the paths that hold only
    the error (the Claude planner client, the merged reply's plan), so the code is evidence.
    """

    locations: list[str] = []
    codes: list[PlannerSchemaCode] = []
    seen_pairs: set[tuple[str, PlannerSchemaCode]] = set()
    for item in error.errors(include_url=False, include_context=False, include_input=False):
        parts = []
        for part in item["loc"]:
            if isinstance(part, int):
                parts.append("item")
            elif isinstance(part, str) and part in _SAFE_FIELDS:
                parts.append(part)
            else:
                parts.append("unknown")
        label = ".".join(parts[:4]) or "root"
        code = _fixed_error_code(item.get("type"), tuple(item["loc"]))
        if (label, code) not in seen_pairs:
            seen_pairs.add((label, code))
            locations.append(label)
            codes.append(code)
        if len(locations) == 8:
            break
    return PlannerSchemaClassification("payload_validation", tuple(locations), tuple(codes))
