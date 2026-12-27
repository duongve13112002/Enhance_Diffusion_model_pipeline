"""Fixed-label, in-memory classification of failed planner responses."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from image_correction.qwen_client import (
    JsonStructureError,
    QwenClientError,
    parse_single_json_object,
)
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    NEGATION_INVENTORY_FIELDS,
    NEGATIVE_TARGET_ERRORS,
    TYPED_NEGATIVE_PAYLOAD_VERSIONS,
    PlannerCaptureLabel,
    PlannerNonVisualItem,
    PlannerRequirementItem,
    PlannerSchemaCode,
    PlannerSourceSelector,
    RequirementPlannerPayload,
    contextual_role_conflict_facts,
    normalize_negation_inventory_reply,
    planner_binding_failures,
    selector_carrier_conflicts,
    selector_carrier_roles,
)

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
        "less_than_equal",
        "string_type",
        "too_long",
        "too_short",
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
        "change_kind",
        "requested_edit",
        "negative_target",
    }
)
# The names the payload models themselves declare may appear in a location (so a refused optional
# field is named); derived from the models, not copied, and any other key stays masked.
_LOCATION_FIELDS = (
    _SAFE_FIELDS
    | frozenset(PlannerRequirementItem.model_fields)
    | frozenset(PlannerNonVisualItem.model_fields)
    | frozenset(PlannerSourceSelector.model_fields)
    | frozenset(RequirementPlannerPayload.model_fields)
)
_ROOT_CODES: dict[str, PlannerSchemaCode] = {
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
# Custom error types of the payload models' validators, whatever their location. Every custom
# ``PydanticCustomError`` type (and no plain ``ValueError``) raised by a validator of
# ``RequirementPlannerPayload`` or the models it nests must be listed here or in ``_ROOT_CODES``
# (test_planner_schema_codes pins that), so a new validator cannot fall to ``other_validation``.
_CUSTOM_CODES: dict[str, PlannerSchemaCode] = {
    # The active decoder places a wire mismatch on contract_version.
    "planner_binding_version": "binding_version",
    "planner_source_offset_pair": "source_offset_pair",
    "planner_source_offset_order": "source_offset_order",
    "planner_duplicate_dependency_index": "duplicate_dependency_index",
    "planner_excerpt_blank": "excerpt_blank",
    "planner_item_flag": "requested_edit_not_negative",
    "planner_clarification_question": "clarification_question_invalid",
    **dict.fromkeys(NEGATIVE_TARGET_ERRORS, "negative_target_binding"),
}
_NON_OBJECT_CODES: dict[str, PlannerSchemaCode] = {
    "requirements": "item_non_object",
    "non_visual": "non_visual_item_non_object",
}
PLANNER_PAYLOAD_ERROR_CODES: dict[str, PlannerSchemaCode] = {**_ROOT_CODES, **_CUSTOM_CODES}


@dataclass(frozen=True, slots=True)
class PlannerSchemaClassification:
    category: PlannerSchemaCategory
    locations: tuple[str, ...]
    codes: tuple[PlannerSchemaCode, ...] = ()


def schema_evidence_fields(
    classification: PlannerSchemaClassification | None,
    capture: PlannerCaptureLabel | None = None,
) -> dict[str, Any]:
    """``PlannerAttemptEvidence`` keyword fields for a classification and a saved-reply label."""

    fields: dict[str, Any] = {}
    if classification is not None:
        fields = {
            "schema_error_category": classification.category,
            "schema_error_locations": classification.locations,
            "schema_error_codes": classification.codes,
        }
    if capture is not None:
        fields["schema_failure_capture"] = capture
    return fields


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
    if error_type == "model_type":
        if not location:
            return "root_non_object"
        if len(location) == 2 and isinstance(location[0], str) and location[0] in _NON_OBJECT_CODES:
            return _NON_OBJECT_CODES[location[0]]
        if location == ("clarification",):
            return "clarification_non_object"
    if isinstance(error_type, str) and error_type in _CUSTOM_CODES:
        return _CUSTOM_CODES[error_type]
    if error_type == "string_unicode":
        return "string_not_unicode"
    if error_type == "missing":
        return "field_missing"
    if error_type == "extra_forbidden":
        return "field_extra"
    if isinstance(error_type, str) and error_type in _KNOWN_FIELD_ERROR_TYPES:
        return "field_invalid"
    return "other_validation"


@dataclass(frozen=True, slots=True)
class PlannerErrorDetail:
    """One Pydantic error as the offline replay prints it: type, location and fixed code."""

    error_type: str
    location: str
    code: PlannerSchemaCode


def planner_error_details(error: ValidationError, *, limit: int) -> tuple[PlannerErrorDetail, ...]:
    """Error types and locations (list positions kept, unknown names masked); never a value."""

    details: list[PlannerErrorDetail] = []
    for item in error.errors(include_url=False, include_context=False, include_input=False):
        raw_type = item.get("type")
        parts = [
            str(part)
            if isinstance(part, int)
            else part
            if isinstance(part, str) and part in _LOCATION_FIELDS
            else "unknown"
            for part in item["loc"]
        ]
        details.append(
            PlannerErrorDetail(
                error_type=raw_type if isinstance(raw_type, str) else "unknown",
                location=".".join(parts) or "root",
                code=_fixed_error_code(raw_type, tuple(item["loc"])),
            )
        )
        if len(details) == limit:
            break
    return tuple(details)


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
            elif isinstance(part, str) and part in _LOCATION_FIELDS:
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


# Decisions 579/580/585: a reply the payload model refused is repaired once when the application
# can say which item broke which rule and the previous reply holds everything needed to fix it: a
# field's presence or bound, a blank excerpt, a flag on a kind that cannot carry it, a clarification
# question that is not one line, and every deterministic binding rule. The repaired reply is
# validated by the same payload model and held to the first reply like any repair
# (``_hold_repair_to_first_reply``: the first reply bound nothing, so the repair may carry no edit
# flag), so a repair raises no authority. A refused repair is final. Decision 988 adds an extra key
# (``field_extra``): the repair names its object by list position, never the model-written key
# (a malformed key such as ``", right_context"`` ended a job with no repair). Decision 990: every
# first reply refused with only these labels gets that one repair on every route, including a v16
# edit whose selectors cannot be read back (no selector baseline is invented).
REPAIRABLE_SCHEMA_CODES: frozenset[PlannerSchemaCode] = frozenset(
    {
        "field_missing",
        "field_invalid",
        "field_extra",
        "excerpt_blank",
        "requested_edit_not_negative",
        "clarification_question_invalid",
        "binding_duplicate",
        "binding_self",
        "binding_range",
        "binding_cycle",
        "binding_kind",
        "binding_target_kind",
        "binding_segment",
        "negative_target_binding",
    }
)
# Everything else is final. A wrong shape (no item to point at), a lone surrogate (cannot be shown
# back), an unsupported contract version and an unclassified error are refused as before; the
# historical labels are kept only so durable evidence revalidates and no validator of the current
# payload raises them.
FINAL_SCHEMA_CODES: frozenset[PlannerSchemaCode] = frozenset(
    {
        "item_non_object",
        "root_non_object",
        "non_visual_item_non_object",
        "clarification_non_object",
        "string_not_unicode",
        "binding_version",
        "other_validation",
        "reason_pattern_invalid",
        "reason_length_invalid",
        "reason_type_invalid",
        "duplicate_unresolved_reason",
        "complete_without_requirements",
        "complete_with_unresolved_reasons",
        "incomplete_without_reason",
        "self_dependency",
        "dependency_out_of_range",
        "source_offset_pair",
        "source_offset_order",
        "duplicate_dependency_index",
    }
)
# Fixed wording of the custom (non-bound) refusals, keyed by their error type; never a value.
_PROBLEM_PHRASES: dict[str, str] = {
    "planner_excerpt_blank": "is blank; copy the real text of the prompt",
    "planner_item_flag": "requested_edit is allowed only on a negative or an event item",
    "planner_clarification_question": "must be one visible line",
    "planner_binding_duplicate": "depends_on lists a position more than once",
    "planner_binding_self": "depends_on lists the item's own position",
    "planner_binding_range": "depends_on lists a position outside the requirements list",
    "planner_binding_cycle": "depends_on lists a position that closes a cycle",
    "planner_binding_kind": "depends_on is not allowed on this kind of item",
    "planner_binding_target_kind": "depends_on lists an item that is not an entity",
    "planner_binding_segment": "depends_on lists an item of another segment",
    # The covered_by rules (reported under their own codes by ``planner_binding_failures``).
    "planner_coverage_kind": (
        "covered_by is allowed only on an event with requested_edit true; omit it here"
    ),
    "planner_coverage_duplicate": "covered_by lists a position more than once",
    "planner_coverage_self": "covered_by lists the item's own position",
    "planner_coverage_range": "covered_by lists a position outside the requirements list",
    "planner_coverage_target_kind": (
        "covered_by lists a command event; it must list retained visual items"
    ),
}
# Fixed wording per pydantic error type: the bound that was broken, never its limit and never the
# value the model wrote (a repair message must not teach a value).
_BOUND_LABELS: dict[str, str] = {
    "missing": "required field is absent",
    "string_too_short": "is shorter than the minimum length",
    "string_too_long": "is longer than the maximum length",
    "string_pattern_mismatch": "has a form the field does not allow",
    "greater_than_equal": "is below the minimum value",
    "less_than_equal": "is above the maximum value",
    "too_short": "has fewer entries than the minimum",
    "too_long": "has more entries than the maximum",
    "enum": "is not an allowed value",
    "literal_error": "is not an allowed value",
    "bool_type": "has the wrong type",
    "int_type": "has the wrong type",
    "string_type": "has the wrong type",
    "tuple_type": "has the wrong type",
    # Decision 988: the key name is untrusted model text and is never shown; the position names the
    # object that holds it (``planner_field_problems`` drops the key from the location).
    "extra_forbidden": "has a key the output schema does not define; delete every such key",
}
MAX_REFUSAL_PROBLEMS = 8
# Protocol-bound repair phrase of an empty ``clarification.question`` (fixed text, no value).
_EMPTY_QUESTION_LABEL = (
    "is empty; omit the whole clarification object when the prompt is clear, or write the "
    "one question that a truly unclear prompt needs"
)


def planner_refusal_repairable(category: str | None, codes: Sequence[str]) -> bool:
    """Whether every fixed label of a refused payload is one the application can point at."""

    return (
        category == "payload_validation"
        and bool(codes)
        and all(code in REPAIRABLE_SCHEMA_CODES for code in codes)
    )


def planner_binding_problems(
    requirements: Sequence[PlannerRequirementItem],
    *,
    limit: int = MAX_REFUSAL_PROBLEMS,
    typed_negatives: bool = False,
) -> tuple[str, ...]:
    """``requirements[2]: depends_on lists an item that is not an entity (position 5)``.

    A model validator has no item location, so the positions come from the reply's own items
    through the one rule function the validator uses. Positions are list positions of the
    previous reply, never text.
    """

    problems: list[str] = []
    for code, item, target in planner_binding_failures(
        requirements, typed_negatives=typed_negatives
    ):
        where = "requirements" if item is None else f"requirements[{item}]"
        suffix = "" if target is None else f" (position {target})"
        if code in NEGATIVE_TARGET_ERRORS:
            text = f"{where}.negative_target: {NEGATIVE_TARGET_ERRORS[code]}{suffix}"
        else:
            text = f"{where}: {_PROBLEM_PHRASES[code]}{suffix}"
        if text not in problems:
            problems.append(text)
        if len(problems) == limit:
            break
    return tuple(problems)


# Fixed wording of the field a role rule also needs: (field, phrase), keyed by the rule's need.
_ROLE_NEED_PHRASES: dict[str, tuple[str, str]] = {
    "covered_by": ("covered_by", "a non-empty covered_by"),
    "count_basis_removed": ("count_basis", "count_basis removed"),
}


def planner_role_problems(
    requirements: Sequence[PlannerRequirementItem],
    carriers: Sequence[int] = (),
    *,
    limit: int = MAX_REFUSAL_PROBLEMS,
) -> tuple[str, ...]:
    """``requirements[1].role: retained does not fit kind entity with change_kind object_add``.

    The v6 role refusal has no location of its own (a model validator). The row, the observed
    role and the allowed set come from the one rule function the validator uses, so a line exists
    exactly when the validator refuses that row. Only list positions, enum members and role
    literals appear, never a reply string.
    """

    problems: list[str] = []
    for conflict in contextual_role_conflict_facts(requirements):
        where = f"requirements[{conflict.position}]"
        need_field, need_phrase = _ROLE_NEED_PHRASES.get(conflict.need or "", ("", ""))
        if conflict.role in conflict.allowed:
            # The role fits; the field it also needs is the broken part.
            problems.append(f"{where}.{need_field}: role {conflict.role} needs {need_phrase}")
        else:
            fit = f"kind {conflict.kind.value}"
            if conflict.change_kind is not None:
                fit += f" with change_kind {conflict.change_kind.value}"
            if conflict.requested_edit:
                fit += " and requested_edit true"
            observed = "absent" if conflict.role is None else conflict.role
            allowed = " or ".join(conflict.allowed)
            if conflict.need is not None:
                allowed += f" (needs {need_phrase})"
            problems.append(f"{where}.role: {observed} does not fit {fit}; allowed role: {allowed}")
    for carrier in selector_carrier_conflicts(requirements, carriers):
        where = f"source_selectors[{carrier.selector}].edit_carrier"
        if not carrier.in_range:
            problems.append(f"{where}: position {carrier.carrier} is outside the requirements list")
        else:
            seen = "no role" if carrier.carrier_role is None else f"role {carrier.carrier_role}"
            carrier_roles = " or ".join(selector_carrier_roles())
            problems.append(
                f"{where}: position {carrier.carrier} has {seen}; "
                f"a carrier row has role {carrier_roles}"
            )
    return tuple(problems[:limit])


def planner_field_problems(
    error: ValidationError, *, limit: int = MAX_REFUSAL_PROBLEMS, inventories: bool = False
) -> tuple[str, ...]:
    """``requirements[3].image_index_quote: is shorter than the minimum length`` per refusal.

    The path keeps list positions and names only fields the payload models declare (any other key
    is masked); the label is a fixed phrase of the broken bound. No value, no limit, no input.
    """

    problems: list[str] = []
    seen: set[str] = set()
    for item in error.errors(include_url=False, include_context=False, include_input=False):
        error_type = str(item.get("type"))
        # A binding error has no item location here; ``planner_binding_problems`` names them.
        label = _BOUND_LABELS.get(error_type) or (
            None if error_type.startswith("planner_binding_") else _PROBLEM_PHRASES.get(error_type)
        )
        if label is None:
            continue
        path = ""
        location = tuple(item["loc"])
        if error_type == "extra_forbidden":
            # The last part of this location is the offending key itself: point at its object.
            location = location[:-1]
        if (
            inventories
            and location[:1] == ("requirements",)
            and location[2:3] == ("negation_evidence",)
        ):
            wire_name = next(
                (
                    field
                    for field in NEGATION_INVENTORY_FIELDS
                    if location[3:4] == (field.removeprefix("negation_"),)
                ),
                None,
            )
            if wire_name is not None:
                location = (*location[:2], wire_name, *location[4:])
        for part in location:
            if isinstance(part, int):
                path += f"[{part}]"
            else:
                name = (
                    part
                    if part in _LOCATION_FIELDS
                    or (inventories and part in NEGATION_INVENTORY_FIELDS)
                    else "unknown"
                )
                path += f".{name}" if path else name
        if path == "clarification.question" and error_type == "string_too_short":
            # b1fix C1: an empty question is a clear prompt that still wrote the optional
            # object; the repair is to omit the object, never to invent a question.
            label = _EMPTY_QUESTION_LABEL
        text = f"{path or 'root'}: {label}"
        if text not in seen:
            seen.add(text)
            problems.append(text)
        if len(problems) == limit:
            break
    return tuple(problems)


def planner_field_problems_of_text(
    content: str, max_response_bytes: int, *, inventories: bool = False
) -> tuple[str, ...]:
    """The field problems of a stored refused reply; empty when it parses and validates, or is not
    JSON (the caller then repairs without a problem list)."""

    try:
        raw = parse_single_json_object(content, max_response_bytes)
    except (JsonStructureError, QwenClientError):
        return ()
    parsed: object = raw
    try:
        if inventories:
            parsed = normalize_negation_inventory_reply(raw, require_flat=True)
        RequirementPlannerPayload.model_validate(parsed)
    except ValidationError as error:
        problems = planner_field_problems(error, inventories=inventories)
        if isinstance(parsed, dict) and any(
            str(item.get("type")).startswith("planner_binding_")
            or item.get("type") in NEGATIVE_TARGET_ERRORS
            for item in error.errors(include_url=False, include_context=False, include_input=False)
        ):
            # A binding rule only runs after every field was valid, so the items parse alone.
            items = _valid_items(parsed)
            if items is not None:
                # The validator checks a v6 role before any binding rule, so its rows come first.
                role_problems = (
                    planner_role_problems(items, _selector_carriers(parsed))
                    if parsed.get("contract_version") == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
                    else ()
                )
                problems = (
                    *problems,
                    *role_problems,
                    *planner_binding_problems(
                        items,
                        typed_negatives=parsed.get("contract_version")
                        in TYPED_NEGATIVE_PAYLOAD_VERSIONS,
                    ),
                )
        return problems[:MAX_REFUSAL_PROBLEMS]
    return ()


def _selector_carriers(parsed: Any) -> tuple[int, ...]:
    """The ``edit_carrier`` positions of the reply's selectors; none when any is not a position."""
    raw = parsed.get("source_selectors") if isinstance(parsed, dict) else None
    if not isinstance(raw, list):
        return ()
    carriers: list[int] = []
    for item in raw:
        value = item.get("edit_carrier") if isinstance(item, dict) else None
        # A binding refusal only exists once every field validated, so a position is bounded.
        if type(value) is not int or value < 0:
            return ()
        carriers.append(value)
    return tuple(carriers)


def _valid_items(parsed: Any) -> tuple[PlannerRequirementItem, ...] | None:
    raw = parsed.get("requirements") if isinstance(parsed, dict) else None
    if not isinstance(raw, list):
        return None
    try:
        return tuple(PlannerRequirementItem.model_validate(item) for item in raw)
    except ValidationError:
        return None
