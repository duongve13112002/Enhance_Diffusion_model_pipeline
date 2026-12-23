"""Decision 1052: the pure rules of the generation-leg dispatch.

Fail-closed invariant: a generation leg is admitted only when it is enabled, proven, stopped by a
listed code, scoped by the request or by the implied-scope key, and every reference fits; a record
matches only the stored inputs it was built from. Nothing here reaches an editor.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from path_b_rig import SOURCE
from test_planning_dispatch_admission import unplanned_facts

from image_correction import planning_dispatch as pd
from image_correction import support_assembly
from image_correction.config import CorrectionPlanningDispatchSettings
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED,
    REASON_VERIFIER_VIOLATION_UNPLANNED,
    UNPLANNED_DISPATCH_TOKENS,
)
from image_correction.requirement_reconciliation import PLAN_OPEN_QUESTIONS_REASON
from image_correction.user_supplied_references import UserSuppliedReference

GEN = "gen-0123456789abcdef01234567"
JOB = f"{GEN}-correction"
SHA = "a" * 64
OPEN = PLAN_OPEN_QUESTIONS_REASON


def leg_facts(**changes: Any) -> pd.UnplannedFacts:
    """An untrusted generation ledger with an implied scope and two references: admitted."""

    base = unplanned_facts(
        reason_codes=("prior_ledger_untrusted",),
        user_mask_count=0,
        user_mask_reverified=False,
        generation_leg=True,
        request_global_grant=False,
        deployment_global_grant=True,
        whole_image_ceiling_entry=True,
        route_global_eligible=True,
        generation_enabled=True,
        generation_proven=True,
        generation_scope_implied=True,
        user_reference_count=2,
        user_references_fit=True,
    )
    return replace(base, **changes)


def test_the_two_scopes_are_admitted_under_their_own_reason() -> None:
    assert pd.admit_unplanned(leg_facts()).code == REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED
    explicit = leg_facts(generation_scope_implied=False, generation_scope_requested=True)
    assert pd.admit_unplanned(explicit).code == REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL
    assert REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED in UNPLANNED_DISPATCH_TOKENS


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"generation_enabled": False}, pd.REFUSED_TRIGGER),
        ({"generation_proven": False}, pd.REFUSED_TRIGGER),
        (
            {"generation_enabled": False, "reason_codes": ("planner_execution_failed",)},
            pd.REFUSED_GENERATION_LEG,
        ),
        (
            {"generation_proven": False, "reason_codes": ("planner_execution_failed",)},
            pd.REFUSED_GENERATION_LEG,
        ),
        ({"generation_scope_implied": False}, pd.REFUSED_SCOPE_MISSING),
        # The profile's own grant is not the user's.
        (
            {"generation_scope_implied": False, "request_global_grant": True},
            pd.REFUSED_SCOPE_MISSING,
        ),
        ({"generation_scope_requested": True}, pd.REFUSED_SCOPE_AMBIGUOUS),
        ({"user_mask_count": 1, "user_mask_reverified": True}, pd.REFUSED_SCOPE_AMBIGUOUS),
        ({"deployment_global_grant": False}, pd.REFUSED_GLOBAL_NOT_PERMITTED),
        ({"whole_image_ceiling_entry": False}, pd.REFUSED_GLOBAL_NOT_PERMITTED),
        ({"user_references_fit": False}, pd.REFUSED_REFERENCES_UNFIT),
        ({"carries_references": True}, pd.REFUSED_REFERENCES_NEED_PLAN),
        ({"typed_edit_instruction": False}, pd.REFUSED_NOT_EDIT_JOB),
        ({"reason_codes": (REASON_VERIFIER_VIOLATION_UNPLANNED,)}, pd.REFUSED_TRIGGER),
        ({"route_cloud_boundary": True, "allow_cloud": False}, pd.REFUSED_CLOUD_NOT_ALLOWED),
    ],
)
def test_one_missing_condition_refuses(changes: dict[str, Any], code: str) -> None:
    assert pd.admit_unplanned(leg_facts(**changes)).code == code


def test_references_outside_the_leg_still_need_a_plan() -> None:
    facts = unplanned_facts(user_reference_count=1, user_references_fit=True)
    assert pd.admit_unplanned(facts).code == pd.REFUSED_REFERENCES_NEED_PLAN


NEW_FACTS = (
    "generation_enabled",
    "violation_enabled",
    "generation_proven",
    "generation_scope_requested",
    "generation_scope_implied",
    "user_references_fit",
)


@given(
    flips=st.sets(st.sampled_from(NEW_FACTS)),
    leg=st.booleans(),
    grant=st.booleans(),
    count=st.integers(min_value=0, max_value=3),
)
def test_property_a_generation_leg_is_admitted_only_with_every_condition(
    flips: set[str], leg: bool, grant: bool, count: int
) -> None:
    base = leg_facts(generation_leg=leg, request_global_grant=grant, user_reference_count=count)
    facts = replace(base, **{name: not getattr(base, name) for name in flips})
    decision = pd.admit_unplanned(facts)
    proven = leg and facts.generation_enabled and facts.generation_proven
    one_scope = facts.generation_scope_requested is not facts.generation_scope_implied
    # Decision 1066: a job without references needs the image limits proven as well.
    assert decision.admitted is (proven and one_scope and facts.user_references_fit)


@given(value=st.sampled_from([1, None, "true", 0]), name=st.sampled_from(NEW_FACTS))
def test_property_a_new_fact_of_another_type_refuses(value: object, name: str) -> None:
    assert pd.admit_unplanned(leg_facts(**{name: value})).code == pd.REFUSED_FACT_MISSING


# The closed stop list.

KEPT = (
    "audit_reference_role_ambiguous",
    "automatic_request_ambiguous",
    "edit_operation_not_admissible",
    "grouped_change_kind_refused",
    "count_removal_target_collision",
    "replacement_cardinality_conflict",
    "edit_count_verdict_required",
    "prior_ledger_prompt_mismatch",
    "reconciliation_mismatch",
)
CODES = st.sampled_from(
    (*sorted(pd.GENERATION_STOP_DETAILS), *KEPT, OPEN, "placement_not_permitted", "unknown_code")
)


@pytest.mark.parametrize("detail", sorted(pd.GENERATION_STOP_DETAILS))
def test_each_listed_detail_is_taken_only_on_the_leg(detail: str) -> None:
    for codes in ((OPEN, detail), ("placement_not_permitted", detail)):
        assert _trigger(codes, generation_stops=True) == codes[0]
        assert _trigger(codes) is None


@pytest.mark.parametrize("code", KEPT)
def test_each_kept_stop_refuses_alone_and_beside_a_listed_detail(code: str) -> None:
    listed = "attribute_target_not_visible"
    for codes in ((code,), (OPEN, code), (OPEN, listed, code), ("placement_not_permitted", code)):
        assert _trigger(codes, generation_stops=True, violation_stop=True) is None


def _trigger(codes: Any, **options: bool) -> str | None:
    return pd.unplanned_trigger(codes, open_questions_without_edits=False, **options)


@given(details=st.lists(CODES, max_size=4), first=CODES, violation=st.booleans())
def test_property_a_leg_stop_is_taken_iff_its_codes_are_all_listed(
    details: list[str], first: str, violation: bool
) -> None:
    codes = (first, *details)
    unique = len(set(codes)) == len(codes)
    listed = set(details) <= pd.GENERATION_STOP_DETAILS
    expected = (
        unique
        and listed
        and (
            (first == OPEN and details != [])
            or (first == "placement_not_permitted" and len(details) == 1)
        )
    )
    taken = _trigger(codes, generation_stops=True, violation_stop=violation)
    assert taken == (first if expected else None)
    assert _trigger(codes, generation_stops=False, violation_stop=violation) is None


def test_the_violation_needs_both_the_leg_and_its_own_key() -> None:
    codes = (REASON_VERIFIER_VIOLATION_UNPLANNED,)
    assert _trigger(codes, generation_stops=True, violation_stop=True) == codes[0]
    assert _trigger(codes, generation_stops=True) is None
    assert _trigger(codes, violation_stop=True) is None
    assert (
        _trigger(
            (*codes, "attribute_target_not_visible"), generation_stops=True, violation_stop=True
        )
        is None
    )


# Who is a generation leg, and which scope it has.


@given(
    job=st.one_of(st.just(JOB), st.text(max_size=40), st.just(f"{GEN}-correction\n")),
    named=st.one_of(st.just(GEN), st.text(max_size=40), st.none(), st.integers()),
    scope=st.one_of(st.just("whole_image"), st.text(max_size=12), st.none(), st.booleans()),
    given_scope=st.booleans(),
)
def test_property_only_the_reserved_id_of_the_named_job_is_a_leg(
    job: str, named: Any, scope: Any, given_scope: bool
) -> None:
    metadata = {pd.GENERATION_JOB_METADATA_KEY: named}
    if given_scope:
        metadata[pd.GENERATION_EDIT_SCOPE_KEY] = scope
    leg = job == JOB and named == GEN
    assert pd.is_generation_leg(job, metadata) is leg
    expected = None
    if leg:
        expected = (
            "implied" if not given_scope else "global_edit" if scope == "whole_image" else None
        )
    assert pd.generation_scope(job, metadata) == expected


# The record binds every input.


def row(index: int, subject: str = "coat") -> pd.UnplannedReference:
    return pd.UnplannedReference(sha256=hashlib.sha256(bytes([index])).hexdigest(), subject=subject)


def fields(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "request_sha256": SHA,
        "source": SOURCE,
        "instruction": "make the coat match",
        "user_mask": None,
        "global_grant": False,
        "policy_sha256": SHA,
        "route_id": "route-1",
        "capability_id": "capability-1",
        "leg_scope": "implied",
        "references": (row(1), row(2, "eyes")),
    }
    return {**values, **changes}


def leg_record(**changes: Any) -> pd.UnplannedDispatchRecord:
    descriptor = pd.unplanned_descriptor(trigger="prior_ledger_untrusted", **fields(**changes))
    return pd.unplanned_record(
        descriptor,
        first_stop_reasons=("prior_ledger_untrusted",),
        reason=REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED,
    )


REFERENCE_ROWS = st.lists(
    st.builds(row, st.integers(0, 3), st.sampled_from(["coat", "eyes", "co\u0301at", "c\u00f3at"])),
    max_size=3,
)


@given(rows=REFERENCE_ROWS)
def test_property_a_record_matches_only_its_own_reference_rows(
    rows: list[pd.UnplannedReference],
) -> None:
    record = leg_record()
    same = tuple(rows) == fields()["references"]
    assert pd.unplanned_record_matches(record, **fields(references=tuple(rows))) is same


@pytest.mark.parametrize(
    "changes",
    [
        {"leg_scope": "global_edit"},
        {"leg_scope": None, "global_grant": True},
        {"instruction": "make the coat match "},
        {"request_sha256": "b" * 64},
        {"policy_sha256": "b" * 64},
        {"source": b"other"},
        {"route_id": "route-2"},
        {"capability_id": "capability-2"},
        {"references": ()},
    ],
)
def test_a_record_matches_no_other_input(changes: dict[str, Any]) -> None:
    record = leg_record()
    assert pd.unplanned_record_matches(record, **fields())
    assert not pd.unplanned_record_matches(record, **fields(**changes))


def test_a_lone_surrogate_makes_no_descriptor() -> None:
    with pytest.raises(ValueError):
        leg_record(instruction="make it \ud800 red")


def test_a_leg_scope_with_a_mask_makes_no_descriptor() -> None:
    with pytest.raises(ValueError):
        leg_record(user_mask=b"mask")


def test_the_record_names_exactly_the_keys_that_must_stay_on() -> None:
    record = leg_record()
    keys = {
        pd.KEY_UNPLANNED_WITH_USER_SCOPE,
        pd.KEY_UNPLANNED_FROM_GENERATION,
        pd.KEY_IMPLIED_WHOLE_IMAGE_SCOPE,
    }
    assert pd.record_keys_enabled(record, frozenset(keys))
    for key in keys:
        assert not pd.record_keys_enabled(record, frozenset(keys - {key}))


def test_an_ordinary_record_stores_no_new_field() -> None:
    descriptor = pd.unplanned_descriptor(
        trigger="planner_execution_failed",
        **fields(leg_scope=None, global_grant=True, references=()),
    )
    record = pd.unplanned_record(
        descriptor,
        first_stop_reasons=("planner_execution_failed",),
        reason=REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    )
    stored = record.model_dump(mode="json")
    # The exact fields of both documents before decision 1052, written out by hand.
    before = {
        "trigger": "planner_execution_failed",
        "scope": "global_edit",
        "request_sha256": SHA,
        "source_sha256": hashlib.sha256(SOURCE).hexdigest(),
        "instruction_sha256": hashlib.sha256(b"make the coat match").hexdigest(),
        "user_mask_sha256": None,
        "policy_sha256": SHA,
        "route_id": "route-1",
        "capability_id": "capability-1",
    }
    assert stored["descriptor"] == {**before, "instruction": "make the coat match"}
    canonical = json.dumps(
        {**before, "schema": "planning-unplanned-dispatch-v1"},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    assert descriptor.canonical_bytes() == canonical
    assert stored["evidence"] == {
        "path": "unplanned_user_scope",
        "reason": REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
        "first_stop_reasons": ["planner_execution_failed"],
        "config_key": "correction.planning_dispatch.unplanned_with_user_scope",
        "config_value": True,
        "request_sha256": SHA,
        "source_sha256": before["source_sha256"],
        "policy_sha256": SHA,
        "ledger_sha256": None,
        "audit_plan_sha256": None,
        "dispatch_plan_sha256": hashlib.sha256(canonical).hexdigest(),
        "open_question_count": None,
        "scope": "global_edit",
        "user_mask_sha256": None,
        "route_id": "route-1",
        "capability_id": "capability-1",
        "editor_logical_calls": 0,
        "transport_attempts": 0,
        "change_kind_checked": False,
    }


# Constants that repeat another module's.


def test_a_reference_is_bound_as_on_the_planned_path() -> None:
    user = UserSuppliedReference(hashlib.sha256(SOURCE).hexdigest(), "image/png", "coat", SOURCE)
    descriptor = leg_record(
        references=(pd.UnplannedReference(sha256=user.sha256, subject=user.subject),)
    ).descriptor
    (sent,) = pd._unplanned_references(descriptor, (SOURCE,), 64 * 48)
    # Labelled double of a plan with the one edit, requirement and region a plan-less request has.
    edit = SimpleNamespace(
        id=sent.edit_ids[0], requirement_ids=sent.requirement_ids, region_ids=sent.region_ids
    )
    plan = SimpleNamespace(
        edits=(edit,), requirements=(SimpleNamespace(id=sent.requirement_ids[0]),)
    )
    planned = support_assembly._user_reference_binding(
        user,
        SimpleNamespace(max_image_pixels=64 * 48),  # type: ignore[arg-type]
        plan,  # type: ignore[arg-type]
        {user.reference_id: (edit.id,), edit.id: (user.reference_id,)},
        (),
    )
    assert planned == sent


def test_the_dispatch_keys_are_fields_of_the_profile_block() -> None:
    names = set(CorrectionPlanningDispatchSettings.model_fields)
    prefix = "correction.planning_dispatch."
    assert {key.removeprefix(prefix) for key in pd.GENERATION_DISPATCH_KEYS} <= names
    assert all(key.startswith(prefix) for key in pd.GENERATION_DISPATCH_KEYS)
