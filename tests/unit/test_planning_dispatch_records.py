"""Decision 1048 T1: the dispatch descriptor, the dispatch record and the first-stop record.

The descriptor digest binds every field and the instruction's exact UTF-8 bytes; the instruction is
never normalized or altered. The records refuse inconsistent shapes (fail closed).
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import planning_dispatch as pd
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
    REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
)

# Test-only digests (decimal digits, so no fixture reads as a word table).
A, B, C, D, E, F = (str(digit) * 64 for digit in range(1, 7))


def descriptor_fields(instruction: Any = "make the mug red", **changes: Any) -> dict[str, Any]:
    # The helper's digest tolerates the invalid inputs the refusal tests pass on purpose.
    raw = instruction.encode("utf-8", "surrogatepass") if isinstance(instruction, str) else b""
    fields: dict[str, Any] = {
        "trigger": "planner_execution_failed",
        "scope": pd.SCOPE_USER_MASK,
        "request_sha256": A,
        "source_sha256": B,
        "instruction": instruction,
        "instruction_sha256": hashlib.sha256(raw).hexdigest(),
        "user_mask_sha256": C,
        "policy_sha256": D,
        "route_id": "flux2-klein-images-edit",
        "capability_id": "flux2-klein-native-mask",
    }
    fields.update(changes)
    return fields


def test_the_descriptor_binds_its_digest_and_plan_id() -> None:
    descriptor = pd.UnplannedEditDispatch(**descriptor_fields())
    canonical = descriptor.canonical_bytes()
    document = json.loads(canonical)
    assert document["schema"] == pd.UNPLANNED_DESCRIPTOR_SCHEMA
    assert "instruction" not in document
    assert document["instruction_sha256"] == descriptor.instruction_sha256
    assert descriptor.plan_sha256 == hashlib.sha256(canonical).hexdigest()
    assert descriptor.plan_id == "unplanned-" + descriptor.plan_sha256[:24]
    assert canonical == json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": pd.SCOPE_GLOBAL_EDIT, "user_mask_sha256": None},
        {"request_sha256": E},
        {"source_sha256": E},
        {"user_mask_sha256": E},
        {"policy_sha256": E},
        {"route_id": "qwen-image-images-edit"},
        {"capability_id": "flux2-klein-no-mask"},
        {"trigger": "planner_incomplete"},
    ],
)
def test_every_bound_field_moves_the_digest(changes: dict[str, Any]) -> None:
    base = pd.UnplannedEditDispatch(**descriptor_fields())
    changed = pd.UnplannedEditDispatch(**descriptor_fields(**changes))
    assert changed.plan_sha256 != base.plan_sha256
    assert changed.plan_id != base.plan_id


@pytest.mark.parametrize(
    "changes",
    [
        {"trigger": "planner_identity_mismatch"},
        {"trigger": "reconciliation_missing"},
        {"scope": pd.SCOPE_GLOBAL_EDIT},
        {"user_mask_sha256": None},
        {"instruction_sha256": E},
        {"instruction": ""},
        # A lone surrogate is not UTF-8 text, even with its own (surrogatepass) digest.
        {"instruction": "\ud800"},
        {"scope": "whole_image", "user_mask_sha256": None},
        {"route_id": ""},
        {"source_sha256": "A" * 64},
        {"extra": True},
    ],
)
def test_an_inconsistent_descriptor_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        pd.UnplannedEditDispatch(**descriptor_fields(**changes))


def test_the_descriptor_is_strict_and_frozen() -> None:
    descriptor = pd.UnplannedEditDispatch(**descriptor_fields())
    with pytest.raises(ValidationError):
        setattr(descriptor, "route_id", "other")  # noqa: B010 - frozen-model probe
    with pytest.raises(ValidationError):
        pd.UnplannedEditDispatch(**descriptor_fields(instruction=b"make it red"))


def _instructions() -> st.SearchStrategy[str]:
    """Any text without lone surrogates (those are refused, see the refusal test)."""

    return st.text(alphabet=st.characters(codec="utf-8"), min_size=1, max_size=80)


@given(instruction=_instructions())
def test_the_instruction_is_kept_exactly_and_its_digest_is_stable(instruction: str) -> None:
    first = pd.UnplannedEditDispatch(**descriptor_fields(instruction))
    second = pd.UnplannedEditDispatch.model_validate_json(first.model_dump_json())
    # Never normalized, trimmed or re-encoded: the exact code points survive a round trip.
    assert first.instruction == instruction
    assert second.instruction == instruction
    assert first.canonical_bytes() == second.canonical_bytes()
    assert first.plan_sha256 == second.plan_sha256
    assert first.instruction_sha256 == hashlib.sha256(instruction.encode("utf-8")).hexdigest()


@given(instruction=_instructions(), other=_instructions())
def test_two_instructions_share_a_digest_only_when_their_bytes_are_equal(
    instruction: str, other: str
) -> None:
    first = pd.UnplannedEditDispatch(**descriptor_fields(instruction))
    second = pd.UnplannedEditDispatch(**descriptor_fields(other))
    assert (first.plan_sha256 == second.plan_sha256) == (
        instruction.encode("utf-8") == other.encode("utf-8")
    )


@pytest.mark.parametrize(
    "instruction",
    [
        "café",  # NFC
        "cafe\u0301",  # NFD of the same text
        "red\u200bmug",  # zero-width space
        "red\u0007mug",  # control character
        "  padded  ",
        "red\r\nmug",
    ],
)
def test_unicode_forms_are_bound_as_given(instruction: str) -> None:
    descriptor = pd.UnplannedEditDispatch(**descriptor_fields(instruction))
    assert descriptor.instruction == instruction
    nfc = unicodedata.normalize("NFC", instruction)
    if nfc != instruction:
        normalized = pd.UnplannedEditDispatch(**descriptor_fields(nfc))
        assert normalized.plan_sha256 != descriptor.plan_sha256


# --- the dispatch record -------------------------------------------------------------------------


def open_record(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "path": pd.PATH_OPEN_QUESTIONS,
        "reason": REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
        "first_stop_reasons": pd.OPEN_QUESTION_TRIGGER,
        "config_key": pd.KEY_AFTER_OPEN_QUESTIONS,
        "config_value": True,
        "request_sha256": A,
        "source_sha256": B,
        "policy_sha256": C,
        "ledger_sha256": D,
        "audit_plan_sha256": E,
        "dispatch_plan_sha256": F,
        "open_question_count": 2,
        "scope": None,
        "user_mask_sha256": None,
        # T2: path A is recorded at planning time, before a route is chosen (the route is bound
        # by the stored candidate), so it names none; path B names its one route.
        "route_id": None,
        "capability_id": None,
        "editor_logical_calls": 1,
        "transport_attempts": 1,
    }
    fields.update(changes)
    return fields


def unplanned_record(**changes: Any) -> dict[str, Any]:
    fields = open_record(
        path=pd.PATH_UNPLANNED,
        reason=REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
        first_stop_reasons=("audit_execution_failed", "audit_error:audit_provider_failure"),
        config_key=pd.KEY_UNPLANNED_WITH_USER_SCOPE,
        ledger_sha256=None,
        audit_plan_sha256=None,
        open_question_count=None,
        scope=pd.SCOPE_USER_MASK,
        user_mask_sha256=A,
        route_id="flux2-klein-images-edit",
        capability_id="flux2-klein-native-mask",
        change_kind_checked=False,
    )
    fields.update(changes)
    return fields


def test_valid_dispatch_records_round_trip() -> None:
    for fields in (
        open_record(),
        open_record(editor_logical_calls=0, transport_attempts=0),
        open_record(transport_attempts=3),
        unplanned_record(),
        unplanned_record(
            scope=pd.SCOPE_GLOBAL_EDIT,
            user_mask_sha256=None,
            reason=REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
        ),
        unplanned_record(first_stop_reasons=("planner_incomplete",)),
        unplanned_record(first_stop_reasons=pd.OPEN_QUESTION_TRIGGER),
    ):
        record = pd.PlanningDispatchEvidence(**fields)
        assert pd.PlanningDispatchEvidence.model_validate_json(record.model_dump_json()) == record
        assert 'open_questions":[' not in record.model_dump_json()


@pytest.mark.parametrize(
    ("factory", "changes"),
    [
        # One dispatch is a fixed safety rule (Q5).
        (open_record, {"editor_logical_calls": 2, "transport_attempts": 2}),
        (open_record, {"editor_logical_calls": 1, "transport_attempts": 0}),
        (open_record, {"editor_logical_calls": 0, "transport_attempts": 1}),
        (open_record, {"editor_logical_calls": -1}),
        (open_record, {"config_value": False}),
        # Path A keeps two plan identities and its ledger; it has no user scope.
        (open_record, {"dispatch_plan_sha256": E}),
        (open_record, {"ledger_sha256": None}),
        (open_record, {"audit_plan_sha256": None}),
        (open_record, {"open_question_count": None}),
        (open_record, {"open_question_count": 0}),
        (open_record, {"scope": pd.SCOPE_USER_MASK, "user_mask_sha256": A}),
        (open_record, {"config_key": pd.KEY_UNPLANNED_WITH_USER_SCOPE}),
        (open_record, {"reason": REASON_PLANNING_DISPATCH_UNPLANNED_MASK}),
        (open_record, {"first_stop_reasons": ("audit_plan_open_questions", "x")}),
        # T2: path A names no route; path B names both route and capability.
        (open_record, {"route_id": "flux2-klein-images-edit"}),
        (open_record, {"capability_id": "flux2-klein-native-mask"}),
        (unplanned_record, {"route_id": None}),
        (unplanned_record, {"capability_id": None}),
        # T3: path B says the change kind was not checked; path A never carries the field.
        (unplanned_record, {"change_kind_checked": None}),
        (unplanned_record, {"change_kind_checked": True}),
        (open_record, {"change_kind_checked": False}),
        # Path B: a scope, the matching reason and mask, no ledger, an allowlisted trigger.
        (unplanned_record, {"scope": None, "user_mask_sha256": None}),
        (unplanned_record, {"user_mask_sha256": None}),
        (unplanned_record, {"scope": pd.SCOPE_GLOBAL_EDIT}),
        (unplanned_record, {"reason": REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL}),
        (unplanned_record, {"ledger_sha256": D}),
        (unplanned_record, {"open_question_count": 1}),
        (unplanned_record, {"config_key": pd.KEY_AFTER_OPEN_QUESTIONS}),
        (unplanned_record, {"first_stop_reasons": ("planner_identity_mismatch",)}),
        (unplanned_record, {"first_stop_reasons": ("planner_incomplete", "planner_incomplete")}),
        (unplanned_record, {"first_stop_reasons": ()}),
        # Path B reasons pass the same trigger grammar admission used: closed details only.
        (unplanned_record, {"first_stop_reasons": ("audit_execution_failed",)}),
        (unplanned_record, {"first_stop_reasons": ("audit_execution_failed", "audit_error:x")}),
        (unplanned_record, {"first_stop_reasons": ("planner_incomplete", "audit_error:x")}),
        (unplanned_record, {"first_stop_reasons": ("audit_plan_invalid", "Audit_Error_Class:E")}),
        (unplanned_record, {"first_stop_reasons": ("audit_plan_open_questions", "x")}),
        (unplanned_record, {"path": "other"}),
        (unplanned_record, {"open_questions": ["which mug?"]}),
    ],
)
def test_an_inconsistent_dispatch_record_is_refused(factory: Any, changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        pd.PlanningDispatchEvidence(**factory(**changes))


# --- the first-stop record ----------------------------------------------------------------------


def test_the_first_stop_record_accepts_gate_codes_and_refuses_text_or_duplicates() -> None:
    record = pd.PlanningFirstStop(
        stage=pd.STAGE_AUDIT, reasons=("audit_execution_failed", "audit_error_class:ValueError")
    )
    assert json.loads(record.model_dump_json()) == {
        "stage": "audit_stage",
        "reasons": ["audit_execution_failed", "audit_error_class:ValueError"],
    }
    for bad in (
        {"stage": "planner", "reasons": ("planner_incomplete",)},
        {"stage": pd.STAGE_PLANNER, "reasons": ()},
        {"stage": pd.STAGE_PLANNER, "reasons": ("which mug do you mean?",)},
        {"stage": pd.STAGE_PLANNER, "reasons": ("planner_incomplete", "planner_incomplete")},
        {"stage": pd.STAGE_PLANNER, "reasons": ("planner_incomplete",), "question": "x"},
    ):
        with pytest.raises(ValidationError):
            pd.PlanningFirstStop(**bad)
