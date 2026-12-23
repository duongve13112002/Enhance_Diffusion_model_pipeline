"""Decision 1048 T1: the closed admission predicates of the planning-incomplete edit dispatch.

Fail-closed invariant: a predicate admits only when every fact holds and the stop's reason codes
are exactly an allowlisted trigger; a wrong-typed (missing) fact, an unknown code or an extra
reason refuses with one closed code. These are pure functions: nothing here reaches an editor.
"""

from __future__ import annotations

from dataclasses import fields, replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import planning_dispatch as pd
from image_correction.best_effort_edit import PROVIDER_FAILURE_AUDIT_CODES
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
    REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
    REASON_TOKEN,
)
from image_correction.requirement_reconciliation import PLAN_OPEN_QUESTIONS_REASON

OPEN = PLAN_OPEN_QUESTIONS_REASON


def open_facts(**changes: Any) -> pd.OpenQuestionFacts:
    """Branch (a) of a trusted, bound, open-question stop that path A admits."""

    base = pd.OpenQuestionFacts(
        enabled=True,
        automatic=True,
        planning=True,
        cancel_requested=False,
        deadline_expired=False,
        ledger_trusted=True,
        ledger_bound=True,
        audit_bound=True,
        reconciliation_edit=False,
        reason_codes=(OPEN,),
        violated_ids=frozenset({"r1", "r2"}),
        edit_requirement_ids=frozenset({"r1", "r2"}),
        predicate_only_ids=frozenset({"r9"}),
        recommendation_edit=False,
        plan_review=True,
        plan_edit_count=2,
        retrieval_request_count=0,
        unverifiable_requirement=False,
        knowledge_unresolved=False,
        placement_proposal=False,
        placement_review_codes=(),
    )
    return replace(base, **changes)


def unplanned_facts(**changes: Any) -> pd.UnplannedFacts:
    """A planner failure with one reverified user mask that path B admits."""

    base = pd.UnplannedFacts(
        enabled=True,
        automatic=True,
        planning=True,
        cancel_requested=False,
        deadline_expired=False,
        reason_codes=("planner_execution_failed",),
        open_questions_without_edits=False,
        request_readable=True,
        generation_leg=False,
        typed_edit_instruction=True,
        semantic_preservation=True,
        carries_references=False,
        placement_job=False,
        text_expectation=False,
        user_mask_count=1,
        user_mask_reverified=True,
        user_mask_empty=False,
        user_mask_full_canvas=False,
        request_global_grant=False,
        deployment_global_grant=False,
        whole_image_ceiling_entry=False,
        change_kinds_proven=True,
        route_found=True,
        route_single_dispatch=True,
        route_mask_free=False,
        route_global_eligible=False,
        route_cloud_boundary=False,
        allow_cloud=False,
        cloud_editor_calls_remaining=0,
        prompt_fits=True,
        # The source and the encoded mask fit the route's image limits (no reference here).
        user_references_fit=True,
    )
    return replace(base, **changes)


def global_facts(**changes: Any) -> pd.UnplannedFacts:
    """A planner failure with a request and deployment global grant that path B admits."""

    scope: dict[str, Any] = {
        "user_mask_count": 0,
        "user_mask_reverified": False,
        "request_global_grant": True,
        "deployment_global_grant": True,
        "whole_image_ceiling_entry": True,
        "route_global_eligible": True,
    }
    return unplanned_facts(**{**scope, **changes})


# --- positive controls --------------------------------------------------------------------------


def test_the_positive_controls_are_admitted_with_their_own_reason() -> None:
    assert pd.admit_open_questions(open_facts()) == pd.DispatchDecision(
        REASON_PLANNING_DISPATCH_OPEN_QUESTIONS
    )
    assert pd.admit_unplanned(unplanned_facts()).code == REASON_PLANNING_DISPATCH_UNPLANNED_MASK
    assert pd.admit_unplanned(global_facts()).code == REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL
    shortest = {
        "planner_execution_failed": ("planner_execution_failed",),
        "planner_incomplete": ("planner_incomplete",),
        "audit_execution_failed": ("audit_execution_failed", "audit_error:audit_slot_refused"),
        "audit_execution_invalid": ("audit_execution_invalid",),
        "audit_plan_invalid": ("audit_plan_invalid",),
    }
    assert set(shortest) == pd.UNPLANNED_TRIGGERS
    for codes in shortest.values():
        assert pd.admit_unplanned(unplanned_facts(reason_codes=codes)).admitted, codes


def test_codes_are_closed_tokens_and_the_sets_are_disjoint() -> None:
    assert pd.DISPATCH_REASONS.isdisjoint(pd.REFUSAL_CODES)
    for code in pd.DISPATCH_REASONS | pd.REFUSAL_CODES:
        assert REASON_TOKEN.fullmatch(code), code
        assert code.startswith("planning_dispatch_"), code
    assert pd.PLANNING_DISPATCH_GATE == "G40"
    assert pd.MAX_EDITOR_DISPATCHES == 1


# --- path A: explicit negatives per class --------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"enabled": False}, pd.REFUSED_DISABLED),
        ({"automatic": False}, pd.REFUSED_NOT_AUTOMATIC),
        ({"planning": False}, pd.REFUSED_JOB_NOT_PLANNING),
        ({"cancel_requested": True}, pd.REFUSED_CANCELLED),
        ({"deadline_expired": True}, pd.REFUSED_DEADLINE),
        # Identity and binding.
        ({"ledger_trusted": False}, pd.REFUSED_LEDGER_UNTRUSTED),
        ({"ledger_bound": False}, pd.REFUSED_LEDGER_UNBOUND),
        ({"audit_bound": False}, pd.REFUSED_AUDIT_UNBOUND),
        # Trigger: an EDIT reconciliation, an extra or another reason, a duplicate, nothing.
        ({"reconciliation_edit": True}, pd.REFUSED_TRIGGER),
        ({"recommendation_edit": True}, pd.REFUSED_TRIGGER),
        ({"reason_codes": (OPEN, "audit_plan_retrieval_requested")}, pd.REFUSED_TRIGGER),
        ({"reason_codes": ("edit_count_verdict_required", OPEN)}, pd.REFUSED_TRIGGER),
        ({"reason_codes": (OPEN, OPEN)}, pd.REFUSED_TRIGGER),
        ({"reason_codes": ("planner_incomplete",)}, pd.REFUSED_TRIGGER),
        ({"reason_codes": ()}, pd.REFUSED_TRIGGER),
        # Permission widening: branch (b), an edit set wider or narrower than the violated set.
        (
            {"violated_ids": frozenset(), "edit_requirement_ids": frozenset()},
            pd.REFUSED_NO_VIOLATION,
        ),
        ({"edit_requirement_ids": frozenset({"r1", "r2", "r3"})}, pd.REFUSED_EDIT_SET_MISMATCH),
        ({"edit_requirement_ids": frozenset({"r1"})}, pd.REFUSED_EDIT_SET_MISMATCH),
        ({"predicate_only_ids": frozenset({"r2"})}, pd.REFUSED_PREDICATE_PARTICIPANT),
        ({"plan_review": False}, pd.REFUSED_PLAN_NOT_REVIEW),
        ({"plan_edit_count": 0}, pd.REFUSED_PLAN_WITHOUT_EDITS),
        ({"retrieval_request_count": 1}, pd.REFUSED_RETRIEVAL_PENDING),
        ({"unverifiable_requirement": True}, pd.REFUSED_UNVERIFIABLE),
        ({"knowledge_unresolved": True}, pd.REFUSED_KNOWLEDGE_UNRESOLVED),
        ({"placement_proposal": True}, pd.REFUSED_PLACEMENT),
        ({"placement_review_codes": ("placement_not_permitted",)}, pd.REFUSED_PLACEMENT),
    ],
)
def test_path_a_refuses_each_missing_obligation(changes: dict[str, Any], code: str) -> None:
    decision = pd.admit_open_questions(open_facts(**changes))
    assert decision.code == code and not decision.admitted
    assert code in pd.OPEN_QUESTION_REFUSALS


@pytest.mark.parametrize("name", [item.name for item in fields(pd.OpenQuestionFacts)])
@pytest.mark.parametrize("value", [None, "true", 1.0, object()])
def test_path_a_a_missing_or_wrong_typed_fact_refuses(name: str, value: object) -> None:
    facts = open_facts()
    object.__setattr__(facts, name, value)
    assert pd.admit_open_questions(facts).code == pd.REFUSED_FACT_MISSING


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("enabled", 1),
        ("plan_edit_count", True),
        ("plan_edit_count", -1),
        ("reason_codes", [OPEN]),
        ("violated_ids", {"r1", "r2"}),
        ("placement_review_codes", (1,)),
    ],
)
def test_path_a_look_alike_types_refuse(name: str, value: object) -> None:
    facts = open_facts()
    object.__setattr__(facts, name, value)
    assert pd.admit_open_questions(facts).code == pd.REFUSED_FACT_MISSING


def test_a_non_fact_object_refuses_both_paths() -> None:
    wrong: Any = object()
    assert pd.admit_open_questions(wrong).code == pd.REFUSED_FACT_MISSING
    other: Any = open_facts()
    assert pd.admit_unplanned(other).code == pd.REFUSED_FACT_MISSING


def test_open_questions_without_edits_reads_branch_a_independent_of_path_a_key() -> None:
    assert pd.open_questions_need_unplanned(open_facts(plan_edit_count=0)) is True
    assert pd.open_questions_need_unplanned(open_facts(plan_edit_count=0, enabled=False)) is True
    assert pd.open_questions_need_unplanned(open_facts()) is False
    # Branch (b) and an untrusted ledger stay stopped: path B never takes them.
    no_violation: dict[str, Any] = {
        "violated_ids": frozenset(),
        "edit_requirement_ids": frozenset(),
    }
    assert pd.open_questions_need_unplanned(open_facts(plan_edit_count=0, **no_violation)) is False
    assert (
        pd.open_questions_need_unplanned(open_facts(plan_edit_count=0, ledger_trusted=False))
        is False
    )
    assert pd.open_questions_need_unplanned(object()) is False  # type: ignore[arg-type]


def test_only_the_empty_edit_set_hands_an_open_question_stop_to_path_b() -> None:
    """Real facts: the edit ids come from the plan's edits, so an empty plan names none."""

    empty: dict[str, Any] = {"plan_edit_count": 0, "edit_requirement_ids": frozenset()}
    assert pd.open_questions_need_unplanned(open_facts(**empty)) is True
    kept: tuple[dict[str, Any], ...] = (
        {"automatic": False},
        {"cancel_requested": True},
        {"deadline_expired": True},
        {"ledger_bound": False},
        {"audit_bound": False},
        {"violated_ids": frozenset()},
        {"predicate_only_ids": frozenset({"r2"})},
        {"plan_review": False},
        {"retrieval_request_count": 1},
        {"unverifiable_requirement": True},
        {"knowledge_unresolved": True},
        {"placement_proposal": True},
        {"placement_review_codes": ("placement_not_permitted",)},
        {"reason_codes": (OPEN, "audit_plan_retrieval_requested")},
        {"edit_requirement_ids": frozenset({"r1"})},
        # ``False`` equals 0 but is not a count.
        {"plan_edit_count": False},
    )
    for change in kept:
        facts = open_facts(**{**empty, **change})
        assert pd.open_questions_need_unplanned(facts) is False, change


# --- path B: triggers----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "codes",
    [
        ("planner_execution_failed",),
        ("planner_incomplete", "merged_vlm_unavailable:busy"),
        ("audit_execution_failed", "audit_error:audit_provider_failure"),
        ("audit_execution_failed", "audit_error:audit_budget_exhausted"),
        ("audit_execution_failed", "audit_error:response_validation_failed"),
        (
            "audit_execution_failed",
            "audit_error:observation-audit-plan-invalid",
            "audit_reply:schema:missing_field",
        ),
        ("audit_execution_invalid",),
        ("audit_plan_invalid",),
    ],
)
def test_path_b_admits_each_allowlisted_trigger_form(codes: tuple[str, ...]) -> None:
    assert pd.unplanned_trigger(codes, open_questions_without_edits=False) == codes[0]


@pytest.mark.parametrize(
    "codes",
    [
        # Identity and binding stops keep stopping (class S).
        ("planner_identity_mismatch",),
        ("reconciliation_missing",),
        ("reconciliation_mismatch",),
        ("audit_comparison_binding_mismatch",),
        ("verifier_violation_unplanned",),
        ("prior_ledger_untrusted",),
        # Scope, count, knowledge and placement stops.
        ("edit_count_verdict_required",),
        ("audit_plan_retrieval_requested",),
        ("placement_not_permitted",),
        ("prompt_tokens_exceeded",),
        # Details that do not belong to their trigger, or an unknown detail.
        ("audit_execution_failed",),
        ("audit_execution_failed", "audit_error:duplicate-active-audit"),
        ("audit_execution_failed", "audit_error_class:value_error"),
        ("audit_execution_failed", "audit_reply:schema:missing_field"),
        (
            "audit_execution_failed",
            "audit_error:audit_provider_failure",
            "audit_reply:schema:missing_field",
        ),
        (
            "audit_execution_failed",
            "audit_error:audit_provider_failure",
            "audit_error:audit_slot_refused",
        ),
        ("audit_execution_failed", "audit_error:"),
        ("planner_execution_failed", "audit_error:audit_provider_failure"),
        ("planner_incomplete", "merged_vlm_unavailable:busy", "merged_vlm_unavailable:timeout"),
        ("planner_incomplete", "merged_vlm_unavailable:"),
        ("audit_plan_invalid", "audit_error:audit_provider_failure"),
        ("audit_execution_invalid", "planner_incomplete"),
        # The trigger must come first, once.
        ("merged_vlm_unavailable:busy", "planner_incomplete"),
        ("planner_incomplete", "planner_incomplete"),
        # Path A's own trigger without the empty-edit-set fact, or with any detail.
        (OPEN,),
        ("Planner_incomplete",),
        (),
    ],
)
def test_path_b_refuses_every_other_stop_shape(codes: tuple[str, ...]) -> None:
    assert pd.unplanned_trigger(codes, open_questions_without_edits=False) is None
    assert pd.admit_unplanned(unplanned_facts(reason_codes=codes)).code == pd.REFUSED_TRIGGER


def test_path_b_takes_the_open_question_stop_only_when_path_a_had_no_edit_to_send() -> None:
    assert pd.unplanned_trigger((OPEN,), open_questions_without_edits=True) == OPEN
    assert (
        pd.unplanned_trigger(
            (OPEN, "audit_plan_retrieval_requested"), open_questions_without_edits=True
        )
        is None
    )
    as_list: Any = ["planner_incomplete"]
    assert pd.unplanned_trigger(as_list, open_questions_without_edits=False) is None
    as_int: Any = 1
    assert (
        pd.unplanned_trigger(("planner_incomplete",), open_questions_without_edits=as_int) is None
    )
    admitted = pd.admit_unplanned(
        unplanned_facts(reason_codes=(OPEN,), open_questions_without_edits=True)
    )
    assert admitted.code == REASON_PLANNING_DISPATCH_UNPLANNED_MASK


def test_the_reply_failure_codes_match_the_audit_service_pairing() -> None:
    from image_correction import audit_service

    pairing = audit_service._PLACEMENT_REPLY_FAILURES | {"observation-audit-plan-invalid"}
    assert pairing == pd.REPLY_FAILURE_AUDIT_CODES
    assert pd.REPLY_FAILURE_AUDIT_CODES.isdisjoint(PROVIDER_FAILURE_AUDIT_CODES)


def test_path_b_takes_every_provider_failure_code() -> None:
    """Decision 1058: an audit a provider's safety filter blocked is one of them."""

    assert "audit_safety_blocked" in PROVIDER_FAILURE_AUDIT_CODES
    for code in PROVIDER_FAILURE_AUDIT_CODES:
        codes = ("audit_execution_failed", f"audit_error:{code}")
        assert pd.unplanned_trigger(codes, open_questions_without_edits=False) == codes[0]


# --- path B: explicit negatives per class --------------------------------------------------------


@pytest.mark.parametrize(
    ("factory", "changes", "code"),
    [
        (unplanned_facts, {"enabled": False}, pd.REFUSED_DISABLED),
        (unplanned_facts, {"automatic": False}, pd.REFUSED_NOT_AUTOMATIC),
        (unplanned_facts, {"planning": False}, pd.REFUSED_JOB_NOT_PLANNING),
        (unplanned_facts, {"cancel_requested": True}, pd.REFUSED_CANCELLED),
        (unplanned_facts, {"deadline_expired": True}, pd.REFUSED_DEADLINE),
        (unplanned_facts, {"request_readable": False}, pd.REFUSED_REQUEST_UNREADABLE),
        (unplanned_facts, {"semantic_preservation": False}, pd.REFUSED_NOT_SEMANTIC),
        # Reference dropping: any reference needs a plan.
        (unplanned_facts, {"carries_references": True}, pd.REFUSED_REFERENCES_NEED_PLAN),
        (global_facts, {"carries_references": True}, pd.REFUSED_REFERENCES_NEED_PLAN),
        (unplanned_facts, {"placement_job": True}, pd.REFUSED_PLACEMENT),
        (unplanned_facts, {"text_expectation": True}, pd.REFUSED_TEXT_EXPECTATION),
        # Scope: both, neither, a second mask, a stale, empty or full-canvas mask.
        (unplanned_facts, {"request_global_grant": True}, pd.REFUSED_SCOPE_AMBIGUOUS),
        (unplanned_facts, {"user_mask_count": 0}, pd.REFUSED_SCOPE_MISSING),
        (unplanned_facts, {"user_mask_count": 2}, pd.REFUSED_MASK_INVALID),
        (unplanned_facts, {"user_mask_reverified": False}, pd.REFUSED_MASK_INVALID),
        (unplanned_facts, {"user_mask_empty": True}, pd.REFUSED_MASK_INVALID),
        (unplanned_facts, {"user_mask_full_canvas": True}, pd.REFUSED_MASK_INVALID),
        # Permission widening: a request grant without the deployment's, or without a ceiling.
        (global_facts, {"deployment_global_grant": False}, pd.REFUSED_GLOBAL_NOT_PERMITTED),
        (global_facts, {"whole_image_ceiling_entry": False}, pd.REFUSED_GLOBAL_NOT_PERMITTED),
        (unplanned_facts, {"change_kinds_proven": False}, pd.REFUSED_CHANGE_KIND_UNPROVEN),
        (global_facts, {"change_kinds_proven": False}, pd.REFUSED_CHANGE_KIND_UNPROVEN),
        # Route: none, a mask-free route for a mask job, a route not qualified for global.
        (unplanned_facts, {"route_found": False}, pd.REFUSED_NO_ROUTE),
        # T3: a route that cannot cap its attempt, and grants copied from the profile.
        (
            unplanned_facts,
            {"route_single_dispatch": False},
            pd.REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
        ),
        (unplanned_facts, {"generation_leg": True}, pd.REFUSED_GENERATION_LEG),
        (global_facts, {"generation_leg": True}, pd.REFUSED_GENERATION_LEG),
        # Decision 1060: a prompt that describes a picture is not an edit instruction.
        (unplanned_facts, {"typed_edit_instruction": False}, pd.REFUSED_NOT_EDIT_JOB),
        (global_facts, {"typed_edit_instruction": False}, pd.REFUSED_NOT_EDIT_JOB),
        (unplanned_facts, {"route_mask_free": True}, pd.REFUSED_MASK_UNSUPPORTED),
        (global_facts, {"route_global_eligible": False}, pd.REFUSED_GLOBAL_UNSUPPORTED),
        # Cloud: boundary without permission, or without one editor call left.
        (unplanned_facts, {"route_cloud_boundary": True}, pd.REFUSED_CLOUD_NOT_ALLOWED),
        (
            unplanned_facts,
            {"route_cloud_boundary": True, "allow_cloud": True},
            pd.REFUSED_CLOUD_BUDGET,
        ),
        (unplanned_facts, {"prompt_fits": False}, pd.REFUSED_PROMPT_UNFIT),
    ],
)
def test_path_b_refuses_each_missing_obligation(
    factory: Any, changes: dict[str, Any], code: str
) -> None:
    decision = pd.admit_unplanned(factory(**changes))
    assert decision.code == code and not decision.admitted
    assert code in pd.UNPLANNED_REFUSALS


def test_a_cloud_route_with_permission_and_one_call_is_admitted() -> None:
    facts = unplanned_facts(
        route_cloud_boundary=True, allow_cloud=True, cloud_editor_calls_remaining=1
    )
    assert pd.admit_unplanned(facts).admitted


@pytest.mark.parametrize("name", [item.name for item in fields(pd.UnplannedFacts)])
@pytest.mark.parametrize("value", [None, "1", 1.5])
def test_path_b_a_missing_or_wrong_typed_fact_refuses(name: str, value: object) -> None:
    facts = unplanned_facts()
    object.__setattr__(facts, name, value)
    assert pd.admit_unplanned(facts).code == pd.REFUSED_FACT_MISSING


# --- Q3: the change-kind rule is one named, fail-closed input -----------------------------------


def test_change_kinds_are_proven_only_when_the_grant_covers_the_whole_ceiling() -> None:
    ceiling = frozenset({"attribute", "object_remove"})
    assert pd.unplanned_change_kinds_proven(ceiling, ceiling) is True
    assert pd.unplanned_change_kinds_proven(ceiling | {"pose"}, ceiling) is True
    assert pd.unplanned_change_kinds_proven(frozenset({"attribute"}), ceiling) is False
    assert pd.unplanned_change_kinds_proven(ceiling, frozenset()) is False
    mutable: Any = set(ceiling)
    assert pd.unplanned_change_kinds_proven(mutable, ceiling) is False
    listed: Any = list(ceiling)
    assert pd.unplanned_change_kinds_proven(ceiling, listed) is False


# --- Hypothesis: admitted if and only if the reason codes are exactly the allowlist ------------

KNOWN_CODES = sorted(
    {
        OPEN,
        *pd.UNPLANNED_TRIGGERS,
        "planner_identity_mismatch",
        "reconciliation_missing",
        "reconciliation_mismatch",
        "edit_count_verdict_required",
        "audit_plan_retrieval_requested",
        "observation_recommendation_conflict",
        "placement_not_permitted",
        "audit_error:audit_provider_failure",
        "audit_error:response_validation_failed",
        "audit_reply:schema:missing_field",
        "merged_vlm_unavailable:busy",
    }
)
reason_tuples = st.lists(
    st.one_of(st.sampled_from(KNOWN_CODES), st.from_regex(REASON_TOKEN, fullmatch=True)),
    max_size=4,
).map(tuple)


@given(codes=reason_tuples)
def test_path_a_admits_iff_the_reason_codes_are_exactly_the_open_question_trigger(
    codes: tuple[str, ...],
) -> None:
    decision = pd.admit_open_questions(open_facts(reason_codes=codes))
    assert decision.admitted == (codes == (OPEN,))
    assert decision.admitted or decision.code == pd.REFUSED_TRIGGER


@given(
    codes=reason_tuples,
    without_edits=st.booleans(),
    data=st.data(),
)
def test_path_b_admits_iff_the_trigger_grammar_accepts_the_reason_codes(
    codes: tuple[str, ...], without_edits: bool, data: st.DataObject
) -> None:
    facts = data.draw(st.sampled_from([unplanned_facts, global_facts]))(
        reason_codes=codes, open_questions_without_edits=without_edits
    )
    trigger = pd.unplanned_trigger(codes, open_questions_without_edits=without_edits)
    decision = pd.admit_unplanned(facts)
    assert decision.admitted == (trigger is not None)
    if trigger is not None:
        # The trigger is always the first code and one of the closed path B triggers.
        assert trigger == codes[0]
        assert trigger in pd.UNPLANNED_TRIGGERS or (trigger == OPEN and without_edits)
        assert codes.count(trigger) == 1


def _boolean_facts(facts: Any) -> list[str]:
    return [item.name for item in fields(facts) if type(getattr(facts, item.name)) is bool]


@given(flips=st.sets(st.sampled_from(_boolean_facts(open_facts())), min_size=1))
def test_path_a_any_flipped_obligation_refuses(flips: set[str]) -> None:
    facts = open_facts(**{name: not getattr(open_facts(), name) for name in flips})
    decision = pd.admit_open_questions(facts)
    assert not decision.admitted
    assert decision.code in pd.OPEN_QUESTION_REFUSALS


@given(
    flips=st.sets(st.sampled_from(_boolean_facts(unplanned_facts())), min_size=1),
    factory=st.sampled_from([unplanned_facts, global_facts]),
)
def test_path_b_flipped_facts_never_widen_admission(flips: set[str], factory: Any) -> None:
    """Flipping facts admits only when the result is itself a complete positive scope."""

    base = factory()
    facts = replace(base, **{name: not getattr(base, name) for name in flips})
    decision = pd.admit_unplanned(facts)
    assert decision.code in pd.UNPLANNED_REFUSALS | pd.DISPATCH_REASONS
    if decision.admitted:
        # Every obligation of the admitted scope still holds after the flips.
        mask = decision.code == REASON_PLANNING_DISPATCH_UNPLANNED_MASK
        assert facts.enabled and facts.automatic and facts.planning
        assert not facts.cancel_requested and not facts.deadline_expired
        assert facts.request_readable and facts.semantic_preservation
        assert not facts.generation_leg and facts.route_single_dispatch
        assert facts.typed_edit_instruction
        assert not (facts.carries_references or facts.placement_job or facts.text_expectation)
        assert facts.change_kinds_proven and facts.route_found and facts.prompt_fits
        assert not (facts.route_cloud_boundary and not facts.allow_cloud)
        if mask:
            assert facts.user_mask_reverified and not facts.request_global_grant
            assert not (
                facts.user_mask_empty or facts.user_mask_full_canvas or facts.route_mask_free
            )
        else:
            assert facts.request_global_grant and facts.user_mask_count == 0
            assert facts.deployment_global_grant and facts.whole_image_ceiling_entry
            assert facts.route_global_eligible


@given(
    violated=st.frozensets(st.sampled_from(["r1", "r2", "r3", "r4"])),
    edits=st.frozensets(st.sampled_from(["r1", "r2", "r3", "r4"])),
    predicate=st.frozensets(st.sampled_from(["r1", "r2", "r3", "r4"])),
)
def test_path_a_admits_iff_edit_set_equals_violated_set_and_avoids_predicate_rows(
    violated: frozenset[str], edits: frozenset[str], predicate: frozenset[str]
) -> None:
    decision = pd.admit_open_questions(
        open_facts(violated_ids=violated, edit_requirement_ids=edits, predicate_only_ids=predicate)
    )
    expected = bool(violated) and edits == violated and not (violated & predicate)
    assert decision.admitted == expected
