"""T-FOLD-RISKS fix round 1: the application-owned plan field, the required check arguments,
the digest the fold records and the edit-job marker (reviews A-F1..F4).

Labelled generated stand-ins only: no provider is called, no reply is a live model's output.
"""

from __future__ import annotations

import inspect
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import APPLICATION_OWNED_PLAN_FIELDS, AuditPlan
from image_correction.merged_vlm_service import MergedVlmService
from image_correction.requirement_ledger import (
    RequirementLedger,
    fold_edit_fragments,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import bind_merged_plan
from tests.unit.test_audit_plan import valid_plan, validation_context
from tests.unit.test_fold_order_check import HAT, HAT_SPECS, SHA, led, verdicts

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"


# --- A-F2: a model reply may not set an application-owned field ----------------------------


def test_a_model_reply_naming_the_edit_job_marker_is_refused_as_an_extra_field() -> None:
    reply = {**valid_plan(), "edit_job": "edit-v1"}
    with pytest.raises(ValidationError) as refused:
        AuditPlan.validate_model_reply(reply, context=validation_context())
    assert [(item["type"], item["loc"]) for item in refused.value.errors()] == [
        ("extra_forbidden", ("edit_job",))
    ]


def test_a_model_reply_without_the_marker_validates_and_carries_none() -> None:
    plan = AuditPlan.validate_model_reply(valid_plan(), context=validation_context())
    assert plan.edit_job is None


def test_an_application_assembled_plan_may_carry_the_marker() -> None:
    plan = AuditPlan.validate_payload(
        {**valid_plan(), "edit_job": "edit-v1"}, context=validation_context()
    )
    assert plan.edit_job == "edit-v1"


def test_a_non_mapping_reply_fails_like_before() -> None:
    with pytest.raises(ValidationError):
        AuditPlan.validate_model_reply(["edit_job"], context=validation_context())


def test_the_owned_fields_are_exactly_the_fields_the_model_facing_schema_hides() -> None:
    """A field added to the plan but left out of the schema must be listed (or the test fails)."""

    hidden = set(AuditPlan.model_fields) - set(AuditPlan.model_json_schema()["properties"])
    assert hidden == APPLICATION_OWNED_PLAN_FIELDS


def test_the_full_audit_stage_validates_a_reply_through_the_model_reply_boundary() -> None:
    text = (SRC / "audit_service.py").read_text(encoding="utf-8")
    start = text.index("STAGE_FULL_AUDIT,", text.index("validator=lambda") - 400)
    window = text[start : start + 400]
    assert "AuditPlan.validate_model_reply(" in window
    assert "AuditPlan.validate_payload(" not in window


# --- A-F3: the check argument is explicit, never an off-by-omission default ----------------


@pytest.mark.parametrize(
    ("target", "name"),
    [
        (ledger_from_planner_payload, "order_verdicts"),
        (fold_edit_fragments, "order_verdicts"),
        (bind_merged_plan, "order_check"),
        (MergedVlmService.__init__, "order_check"),
    ],
)
def test_the_order_check_argument_has_no_default(target: Any, name: str) -> None:
    parameter = inspect.signature(target).parameters[name]
    assert parameter.default is inspect.Parameter.empty
    assert "None" in str(parameter.annotation)  # None is still a value: "no check ran"


def test_omitting_the_verdicts_is_a_type_error_not_a_silent_flag_only_fold() -> None:
    with pytest.raises(TypeError, match="order_verdicts"):
        ledger_from_planner_payload(  # type: ignore[call-arg]
            original=None,
            enhanced=None,
            payload=None,
            extraction_method=None,
            provider_id="x",
            attempts=(),
            max_atomic_excerpt_units=4,
            min_blocking_uncovered_run_units=1,
            max_uncovered_unit_fraction=0.34,
            edit_instruction=True,
        )


# --- A-F4: a folded fragment's checker digest is checked against the attempt evidence ------


CONFIRMED = verdicts(HAT, ("Remove", "order", ("the hat",)))


def dumped_checked() -> dict[str, Any]:
    checked = led(HAT, HAT_SPECS, CONFIRMED)
    assert checked.folded_fragments[0].order_check_sha256 == SHA
    return json.loads(checked.model_dump_json())


def test_a_checked_fold_with_its_attempt_evidence_revalidates() -> None:
    assert RequirementLedger.model_validate(dumped_checked()).folded_fragments


def test_a_fragment_naming_a_digest_no_attempt_completed_is_refused() -> None:
    data = dumped_checked()
    data["planner_attempts"][0]["order_check"]["response_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="no attempt completed"):
        RequirementLedger.model_validate(data)


def test_a_fragment_naming_a_digest_with_no_attempt_at_all_is_refused() -> None:
    data = dumped_checked()
    data["planner_attempts"] = []
    with pytest.raises(ValueError, match="no attempt completed"):
        RequirementLedger.model_validate(data)


def test_a_check_that_did_not_complete_cannot_back_a_fragment() -> None:
    data = dumped_checked()
    data["planner_attempts"][0]["order_check"]["outcome"] = "failed"
    with pytest.raises(ValueError):
        RequirementLedger.model_validate(data)


def test_an_event_dropped_after_a_completed_check_must_name_it() -> None:
    data = dumped_checked()
    (event,) = [item for item in data["folded_fragments"] if item["reason"] == "edit_verb_event"]
    del event["order_check_sha256"]
    with pytest.raises(ValueError, match="must name it"):
        RequirementLedger.model_validate(data)


def test_the_flag_only_fold_names_no_digest_and_needs_no_attempt() -> None:
    flag_only = led(HAT, HAT_SPECS)
    assert all(item.order_check_sha256 is None for item in flag_only.folded_fragments)
    assert flag_only.planner_attempts == ()


# --- A-F1: the edit-job marker is a third binding, not a drop key --------------------------


@pytest.mark.parametrize("check", [None, CONFIRMED], ids=["check-off", "cross-check"])
def test_an_edit_job_ledger_carries_the_marker_whatever_the_check_mode(check: Any) -> None:
    edit = json.loads(led(HAT, HAT_SPECS, check).model_dump_json())
    assert edit["edit_job"] == "edit-v1"
    # The marker is the only key an edit job adds: dropping it leaves the ledger's own keys.
    without = deepcopy(edit)
    del without["edit_job"]
    assert set(edit) - set(without) == {"edit_job"}


def test_a_generation_ledger_omits_the_marker_so_its_bytes_are_unchanged() -> None:
    generation = led(HAT, HAT_SPECS, edit=False)
    assert "edit_job" not in json.loads(generation.model_dump_json())
    assert generation.edit_job is None
    assert generation.folded_fragments == ()


def test_the_marker_is_part_of_the_ledger_digest() -> None:
    edit = led(HAT, HAT_SPECS)
    data = json.loads(edit.model_dump_json())
    del data["edit_job"]
    assert RequirementLedger.model_validate(data).sha256 != edit.sha256
