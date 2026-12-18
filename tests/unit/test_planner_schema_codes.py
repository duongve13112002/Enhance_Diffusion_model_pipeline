"""Decision 551: every validator error of the planner payload has its own fixed code."""

from __future__ import annotations

import ast
import inspect
import json
import re
import textwrap
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from image_correction.planner_schema_diagnostics import (
    PLANNER_PAYLOAD_ERROR_CODES,
    classify_failed_planner_text,
    classify_planner_validation_error,
    planner_error_details,
    schema_evidence_fields,
)
from image_correction.requirement_ledger import (
    _BINDING_MESSAGES,
    _COVERAGE_ERRORS,
    PlannerAttemptEvidence,
    PlannerClarification,
    PlannerNonVisualItem,
    PlannerRequirementItem,
    PlannerSchemaCode,
    RequirementPlannerPayload,
)

PRIVATE = "ZZ_PRIVATE_SENTINEL"
ITEM = {"segment": 0, "kind": "entity", "excerpt": "cat"}
# Planner v4 rows: an atomic entity and a negative that depends on item 0 (scope set per row).
ATOMIC = {**ITEM, "atomic": True}
NEGATIVE = {**ITEM, "kind": "negative", "excerpt": "no hat", "depends_on": [0]}


def _reply(**changes: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "contract_version": "3",
        "stage": "requirement_planning",
        "requirements": [dict(ITEM)],
        "non_visual": [],
    }
    reply.update(changes)
    return reply


# (case id, payload, Pydantic error type, location label, fixed code). One row per distinct error
# type a payload validator can raise; the introspection test below fails a validator with no row.
ROWS: list[tuple[str, Any, str, str, str]] = [
    ("root_not_an_object", [], "model_type", "root", "root_non_object"),
    (
        "item_not_an_object",
        _reply(requirements=[PRIVATE]),
        "model_type",
        "requirements.0",
        "item_non_object",
    ),
    (
        "non_visual_not_an_object",
        _reply(non_visual=[PRIVATE]),
        "model_type",
        "non_visual.0",
        "non_visual_item_non_object",
    ),
    (
        "clarification_not_an_object",
        _reply(clarification=PRIVATE),
        "model_type",
        "clarification",
        "clarification_non_object",
    ),
    (
        "item_excerpt_blank",
        _reply(requirements=[{**ITEM, "excerpt": "  "}]),
        "planner_excerpt_blank",
        "requirements.0.excerpt",
        "excerpt_blank",
    ),
    (
        "item_flag_not_negative",
        _reply(requirements=[{**ITEM, "requested_edit": True}]),
        "planner_item_flag",
        "requirements.0",
        "requested_edit_not_negative",
    ),
    (
        "clarification_question",
        _reply(clarification={"interpretation": "none", "question": "a\nb"}),
        "planner_clarification_question",
        "clarification.question",
        "clarification_question_invalid",
    ),
    (
        "lone_surrogate",
        _reply(requirements=[{**ITEM, "excerpt": "a\ud800"}]),
        "string_unicode",
        "requirements.0.excerpt",
        "string_not_unicode",
    ),
    (
        "version_clarification",
        _reply(contract_version="2", clarification={"interpretation": "none", "question": "q"}),
        "planner_binding_version",
        "root",
        "binding_version",
    ),
    (
        "binding_duplicate",
        _reply(requirements=[ITEM, {**ITEM, "kind": "count", "depends_on": [0, 0]}]),
        "planner_binding_duplicate",
        "root",
        "binding_duplicate",
    ),
    (
        "binding_self",
        _reply(requirements=[{**ITEM, "kind": "count", "depends_on": [0]}]),
        "planner_binding_self",
        "root",
        "binding_self",
    ),
    (
        "binding_range",
        _reply(requirements=[{**ITEM, "kind": "count", "depends_on": [5]}]),
        "planner_binding_range",
        "root",
        "binding_range",
    ),
    (
        "binding_cycle",
        _reply(
            requirements=[
                {**ITEM, "kind": "count", "depends_on": [1]},
                {**ITEM, "kind": "count", "depends_on": [0]},
            ]
        ),
        "planner_binding_cycle",
        "root",
        "binding_cycle",
    ),
    (
        "binding_kind",
        _reply(requirements=[ITEM, {**ITEM, "kind": "entity", "depends_on": [0]}]),
        "planner_binding_kind",
        "root",
        "binding_kind",
    ),
    (
        "binding_target_kind",
        _reply(
            requirements=[{**ITEM, "kind": "count"}, {**ITEM, "kind": "count", "depends_on": [0]}]
        ),
        "planner_binding_target_kind",
        "root",
        "binding_target_kind",
    ),
    *[
        (
            f"negative_target_{kind}",
            _reply(contract_version="4", requirements=requirements),
            f"planner_negative_target_{kind}",
            "root",
            "negative_target_binding",
        )
        for kind, requirements in (
            ("missing", [ATOMIC, {**ITEM, "kind": "count", "depends_on": [0]}]),
            (
                "kind",
                [
                    ATOMIC,
                    {**ITEM, "kind": "count", "depends_on": [0], "negative_target": 0},
                ],
            ),
            ("self", [ATOMIC, {**NEGATIVE, "negative_target": 1}]),
            ("range", [ATOMIC, {**NEGATIVE, "negative_target": 5}]),
            ("dependency", [ATOMIC, ATOMIC, {**NEGATIVE, "negative_target": 1}]),
            (
                "entity",
                [
                    ATOMIC,
                    {**ITEM, "kind": "count", "depends_on": [0], "negative_target": "none"},
                    {**NEGATIVE, "negative_target": 1},
                ],
            ),
            ("participants", [ITEM, {**NEGATIVE, "negative_target": "predicate"}]),
            (
                "edit",
                [
                    ATOMIC,
                    {
                        **NEGATIVE,
                        "negative_target": "predicate",
                        "requested_edit": True,
                        "change_kind": "object_remove",
                    },
                ],
            ),
        )
    ],
    (
        "field_missing",
        _reply(requirements=[{"segment": 0, "kind": "entity"}]),
        "missing",
        "requirements.0.excerpt",
        "field_missing",
    ),
    (
        "field_extra",
        _reply(requirements=[{**ITEM, "x": 1}]),
        "extra_forbidden",
        "requirements.0.unknown",
        "field_extra",
    ),
    (
        "field_enum",
        _reply(requirements=[{**ITEM, "kind": PRIVATE}]),
        "enum",
        "requirements.0.kind",
        "field_invalid",
    ),
    (
        "field_change_kind",
        _reply(requirements=[{**ITEM, "change_kind": PRIVATE}]),
        "enum",
        "requirements.0.change_kind",
        "field_invalid",
    ),
    (
        "field_flag_type",
        _reply(requirements=[{**ITEM, "requested_edit": "yes"}]),
        "bool_type",
        "requirements.0.requested_edit",
        "field_invalid",
    ),
    (
        "field_segment_negative",
        _reply(requirements=[{**ITEM, "segment": -1}]),
        "greater_than_equal",
        "requirements.0.segment",
        "field_invalid",
    ),
    (
        "field_literal",
        _reply(contract_version="1"),
        "literal_error",
        "contract_version",
        "field_invalid",
    ),
    (
        "field_string_type",
        _reply(requirements=[{**ITEM, "excerpt": 3}]),
        "string_type",
        "requirements.0.excerpt",
        "field_invalid",
    ),
    (
        "field_string_too_long",
        _reply(clarification={"interpretation": "none", "question": "q" * 5000}),
        "string_too_long",
        "clarification.question",
        "field_invalid",
    ),
    (
        "field_string_too_short",
        _reply(requirements=[{**ITEM, "excerpt": ""}]),
        "string_too_short",
        "requirements.0.excerpt",
        "field_invalid",
    ),
    (
        "field_tuple_type",
        _reply(requirements=PRIVATE),
        "tuple_type",
        "requirements",
        "field_invalid",
    ),
    (
        "field_int_type",
        _reply(requirements=[{**ITEM, "segment": "0"}]),
        "int_type",
        "requirements.0.segment",
        "field_invalid",
    ),
    (
        "field_too_long",
        _reply(requirements=[dict(ITEM)] * 600),
        "too_long",
        "requirements",
        "field_invalid",
    ),
]


@pytest.mark.parametrize(("name", "payload", "error_type", "location", "code"), ROWS)
def test_each_validator_error_type_has_its_own_fixed_code(
    name: str, payload: Any, error_type: str, location: str, code: str
) -> None:
    del name
    with pytest.raises(ValidationError) as caught:
        RequirementPlannerPayload.model_validate(payload)
    details = planner_error_details(caught.value, limit=32)
    assert (error_type, location, code) in {(d.error_type, d.location, d.code) for d in details}
    assert code != "other_validation"
    # The text classifier agrees with the error classifier on the same reply.
    classified = classify_planner_validation_error(caught.value)
    assert code in classified.codes
    assert PRIVATE not in repr(classified) and PRIVATE not in repr(details)


def test_every_new_code_is_declared_and_distinct() -> None:
    declared = set(get_args(PlannerSchemaCode))
    row_codes = {row[4] for row in ROWS}
    assert row_codes <= declared
    assert set(PLANNER_PAYLOAD_ERROR_CODES.values()) <= declared
    # The custom validator types map one-to-one onto codes, except the eight negative-target
    # refusals, which share the single ``negative_target_binding`` label by design (v4).
    prefix = "planner_negative_target_"
    scoped = {
        name: code for name, code in PLANNER_PAYLOAD_ERROR_CODES.items() if name.startswith(prefix)
    }
    assert len(scoped) == 8
    assert set(scoped.values()) == {"negative_target_binding"}
    values = [code for name, code in PLANNER_PAYLOAD_ERROR_CODES.items() if name not in scoped]
    assert len(values) == len(set(values))


_PAYLOAD_MODELS: tuple[type[BaseModel], ...] = (
    RequirementPlannerPayload,
    PlannerRequirementItem,
    PlannerNonVisualItem,
    PlannerClarification,
)
# Every validator of the payload and the models it nests, and the custom error types it raises.
# A new validator is not in this table, so the test fails until it has a row and a code.
_VALIDATORS: dict[str, frozenset[str]] = {
    "RequirementPlannerPayload.validate_bindings": frozenset(
        {
            "planner_binding_version",
            "planner_binding_duplicate",
            "planner_binding_self",
            "planner_binding_range",
            "planner_binding_cycle",
            "planner_binding_kind",
            "planner_binding_target_kind",
            "planner_negative_target_missing",
            "planner_negative_target_kind",
            "planner_negative_target_self",
            "planner_negative_target_range",
            "planner_negative_target_dependency",
            "planner_negative_target_entity",
            "planner_negative_target_participants",
            "planner_negative_target_edit",
        }
    ),
    "PlannerRequirementItem.excerpt_is_not_blank": frozenset({"planner_excerpt_blank"}),
    "PlannerRequirementItem.only_a_negative_or_event_item_is_flagged": frozenset(
        {"planner_item_flag"}
    ),
    "PlannerClarification.question_is_one_visible_line": frozenset(
        {"planner_clarification_question"}
    ),
}


def _declared_validators() -> dict[str, Any]:
    found: dict[str, Any] = {}
    for model in _PAYLOAD_MODELS:
        decorators = model.__pydantic_decorators__
        for group in (decorators.field_validators, decorators.model_validators):
            for name, decorator in group.items():
                found[f"{model.__name__}.{name}"] = decorator.func
    return found


def _raised_types(function: Any) -> tuple[set[str], list[str]]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    custom: set[str] = set()
    plain: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
            continue
        callee = node.exc.func
        name = callee.id if isinstance(callee, ast.Name) else getattr(callee, "attr", "")
        if name == "from_exception_data":
            # Line errors of pydantic's own types (``missing``, ``too_short``, ...): the standard
            # mapping of ``_fixed_error_code`` labels them, pinned by test_diagresp1218_planner_
            # reply_repair (every absent required key is ``field_missing``, never final).
            continue
        if name == "PydanticCustomError":
            first = node.exc.args[0]
            if isinstance(first, ast.Name) and first.id == "error_type":
                # The binding validator raises the first entry of ``planner_binding_failures``
                # as ``planner_binding_error(code)``: a depends_on code is its own wire type, a
                # covered_by code maps to one; the fixed-message table is the complete set of types.
                custom |= set(_BINDING_MESSAGES)
                assert {kind for kind, _message in _COVERAGE_ERRORS.values()} <= set(
                    _BINDING_MESSAGES
                )
                continue
            assert isinstance(first, ast.Constant) and isinstance(first.value, str)
            custom.add(first.value)
        else:
            plain.append(name)
    return custom, plain


def test_no_payload_validator_is_without_a_code() -> None:
    declared = _declared_validators()
    assert set(declared) == set(_VALIDATORS), "a payload validator was added or removed"
    row_types = {row[2] for row in ROWS}
    for name, function in declared.items():
        custom, plain = _raised_types(function)
        # A plain ValueError would be the generic ``value_error`` and fall to other_validation.
        assert not plain, f"{name} raises {plain}; use a PydanticCustomError with its own type"
        assert custom == _VALIDATORS[name], name
        assert custom <= row_types, f"{name} has a type without a mapping-table row"
        for error_type in custom:
            assert error_type in PLANNER_PAYLOAD_ERROR_CODES


def test_unknown_pydantic_types_stay_other_validation() -> None:
    from image_correction.planner_schema_diagnostics import _fixed_error_code

    assert _fixed_error_code("some_future_type", ("requirements",)) == "other_validation"
    assert _fixed_error_code("value_error", ("requirements", 0)) == "other_validation"
    assert _fixed_error_code(None, ()) == "other_validation"


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text().map(lambda value: PRIVATE + value),
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(st.text().map(lambda key: PRIVATE + key), children, max_size=4)
    ),
    max_leaves=12,
)
_FIELDS = st.sampled_from(
    ["requirements", "non_visual", "clarification", "contract_version", "stage"]
)


@given(
    values=st.dictionaries(_FIELDS, _JSON, max_size=5),
    extra=st.dictionaries(st.text().map(lambda key: PRIVATE + key), _JSON, max_size=2),
)
def test_the_classifier_never_returns_input_text(
    values: dict[str, Any], extra: dict[str, Any]
) -> None:
    try:
        RequirementPlannerPayload.model_validate({**values, **extra})
    except ValidationError as caught:
        classified = classify_planner_validation_error(caught)
        details = planner_error_details(caught, limit=32)
        assert PRIVATE not in repr(classified) and PRIVATE not in repr(details)
        assert all(code in get_args(PlannerSchemaCode) for code in classified.codes)
        assert all(
            re.fullmatch(r"[a-z_]+(?:\.[a-z0-9_]+)*", label) for label in classified.locations
        )
        assert all(re.fullmatch(r"[a-z_]+", d.error_type) for d in details)
        text = json.dumps({**values, **extra})
        assert classify_failed_planner_text(text, 1_000_000) == classified


# Nested field names of the items, so the generated errors reach item, non-visual and clarification
# locations (a PRIVATE key or value there must never come back); unknown keys are masked.
_ITEM_FIELDS = [
    "segment",
    "kind",
    "excerpt",
    "depends_on",
    "depends_on_indices",
    "source_start",
    "source_end",
    "source_excerpt",
    "source_locator",
    "change_kind",
    "requested_edit",
    "text",
]
_ITEM_KEYS = st.sampled_from(_ITEM_FIELDS) | st.text().map(lambda key: PRIVATE + key)
_ITEM = st.dictionaries(_ITEM_KEYS, _JSON, max_size=6)
_CLARIFICATION = st.dictionaries(
    st.sampled_from(["interpretation", "question"]) | st.text().map(lambda key: PRIVATE + key),
    _JSON,
    max_size=3,
)
_NESTED = st.fixed_dictionaries(
    {},
    optional={
        "requirements": st.lists(_ITEM | _JSON, max_size=3),
        "non_visual": st.lists(_ITEM | _JSON, max_size=3),
        "clarification": _CLARIFICATION | _JSON,
        "unresolved_reasons": st.lists(_JSON, max_size=3),
        "coverage_complete": _JSON,
        "contract_version": _JSON,
    },
)


@given(values=_NESTED)
def test_the_classifier_never_returns_nested_input_text(values: dict[str, Any]) -> None:
    try:
        RequirementPlannerPayload.model_validate(values)
    except ValidationError as caught:
        classified = classify_planner_validation_error(caught)
        details = planner_error_details(caught, limit=32)
        assert PRIVATE not in repr(classified) and PRIVATE not in repr(details)
        assert all(code in get_args(PlannerSchemaCode) for code in classified.codes)
        assert all(
            re.fullmatch(r"[a-z_]+(?:\.[a-z0-9_]+)*", label) for label in classified.locations
        )
        assert all(
            re.fullmatch(r"[a-z_]+(?:\.[a-z0-9_]+)*", d.location) or d.location == "root"
            for d in details
        )
        assert classify_failed_planner_text(json.dumps(values), 1_000_000) == classified


def test_the_saved_reply_label_belongs_to_a_schema_or_received_response_failure() -> None:
    base = {
        "provider_id": "claude",
        "model_id": "claude-haiku-5-5",
        "attempt": "normal",
        "outcome": "schema_failure",
        "schema_failure_capture": "written",
    }
    parsed = PlannerAttemptEvidence.model_validate(base)
    assert parsed.model_dump()["schema_failure_capture"] == "written"
    # Absent while the switch is off, so stored attempts keep their bytes.
    off = PlannerAttemptEvidence.model_validate(
        {k: v for k, v in base.items() if k != "schema_failure_capture"}
    )
    assert "schema_failure_capture" not in off.model_dump()
    received = {**base, "outcome": "response_failure", "response_sha256": "a" * 64}
    assert PlannerAttemptEvidence.model_validate(received).schema_failure_capture == "written"
    for refused in (
        {**base, "outcome": "response_failure"},  # nothing was received
        {**base, "outcome": "rate_limited", "response_sha256": "a" * 64},
        {**base, "schema_failure_capture": "saved-somewhere"},
    ):
        with pytest.raises(ValidationError):
            PlannerAttemptEvidence.model_validate(refused)


def test_schema_evidence_fields_carry_the_label_only_when_given() -> None:
    assert schema_evidence_fields(None) == {}
    assert schema_evidence_fields(None, "written") == {"schema_failure_capture": "written"}
