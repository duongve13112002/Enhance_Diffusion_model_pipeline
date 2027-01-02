"""The decision-412 labels: role/trigger pairing, the escalation label and the arm vocabulary.

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 5 (evidence
labels). Pure functions and models; no ledger, route or network. Invariant under test: a Claude
call carries exactly the label of its role, so a Haiku-arm call can never be recorded as a
fallback, a count or a Qwen outcome, and the arm vocabulary is closed.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_merged_escalation import _BUDGET_CODES
from image_correction.claude_settings import (
    CLAUDE_ARM_ROLES,
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_COUNT_ROLE,
    CLAUDE_COUNT_TRIGGER,
    CLAUDE_ESCALATION_CALL_ROLES,
    CLAUDE_ESCALATION_TRIGGERS,
    CLAUDE_PRIMARY_VERIFY_ROLE,
    CLAUDE_PRIMARY_VLM_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    escalation_label_admitted,
)
from image_correction.merged_concept_evidence import MergedEscalation, check_escalation_label
from image_correction.planner_attribution import (
    LEDGER_CAUSE_TABLE,
    classify_ledger_failure_cause,
)
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from image_correction.vlm_arm import (
    ARM_DEFAULT_ROUTE,
    ARM_HAIKU_BANNER,
    ARM_HAIKU_PRIMARY,
    ARM_LABELS,
    ARM_UNLABELLED,
    VlmArm,
    arm_of,
    arm_roles_of,
    arm_row_conflict,
    row_arm_label,
)

FALLBACKS = {"per_request", "failure_rate_window"}
# An independent literal: the roles that take the arm's label and the arm window.
ARM_ROLES = (
    "merged_vlm_primary",
    "verification_primary",
    "concept_select_primary",
    "reference_verify_primary",  # R3-REFVERIFY-B: the reference verifier shares the arm's label
    "model_memory_confirm",  # T-E2f: the model-memory confirmer shares the arm's label
    "sam_concept",  # T-VLM-GAPS-1B: the SAM English-concept call shares the arm's label
    "edit_concept_select",  # T64 slice B: the edit planning roles share the arm's label
    "reference_judge",
    "mark_inventory",  # Decision 1214: the source-mark reader shares the arm's label
)


def test_the_names_of_the_new_role_and_label_are_the_documented_ones() -> None:
    assert CLAUDE_PRIMARY_VLM_ROLE == "merged_vlm_primary"
    assert CLAUDE_PRIMARY_VLM_TRIGGER == "primary_vlm_route"
    assert CLAUDE_PRIMARY_VLM_ROLE in CLAUDE_ESCALATION_CALL_ROLES
    assert CLAUDE_PRIMARY_VLM_TRIGGER in CLAUDE_ESCALATION_TRIGGERS


@given(
    role=st.sampled_from([*CLAUDE_ESCALATION_CALL_ROLES, "other", "", "MERGED_VLM_PRIMARY"]),
    trigger=st.sampled_from([*CLAUDE_ESCALATION_TRIGGERS, "other", "", "Primary_VLM_Route"]),
)
@example(role="planner", trigger="primary_vlm_route")
@example(role="sam_concept", trigger="named_sam_concept")
@example(role="merged_vlm_primary", trigger="named_sam_concept")
@example(role="concept_select_primary", trigger="named_primary_route")
def test_property_a_label_is_admitted_exactly_by_the_closed_pairing_table(
    role: str, trigger: str
) -> None:
    # Decision 664 adds a named-window pairing for SAM alongside its primary-arm label.
    if role not in CLAUDE_ESCALATION_CALL_ROLES or trigger not in CLAUDE_ESCALATION_TRIGGERS:
        expected = False
    elif role == CLAUDE_COUNT_ROLE:
        expected = trigger == CLAUDE_COUNT_TRIGGER
    elif role == "prompt_enhancement_primary":
        # Decision 755: the primary rewrite takes only the named primary label.
        expected = trigger == "named_primary_route"
    elif role in {"planner", "reader"}:
        # The standalone arm admits its planner and its reader under the arm's label.
        expected = trigger == CLAUDE_PRIMARY_VLM_TRIGGER
    elif role in ARM_ROLES:
        expected = (
            trigger == CLAUDE_PRIMARY_VLM_TRIGGER
            or (role == "sam_concept" and trigger == "named_sam_concept")
            or (
                role in {"reference_verify_primary", "concept_select_primary"}
                and trigger == "named_primary_route"
            )
        )
    else:
        # Decision 1011: the decision-236 fallback labels are ledger vocabulary; no role takes one.
        expected = False
    assert escalation_label_admitted(role, trigger) is expected


@pytest.mark.parametrize("role", ARM_ROLES)
@pytest.mark.parametrize("trigger", sorted(FALLBACKS | {CLAUDE_COUNT_TRIGGER}))
def test_a_primary_role_never_takes_another_roles_label(role: str, trigger: str) -> None:
    assert not escalation_label_admitted(role, trigger)


@pytest.mark.parametrize(
    "role",
    [
        role
        for role in CLAUDE_ESCALATION_CALL_ROLES
        if role not in (*ARM_ROLES, "planner", "reader")
    ],
)
def test_no_other_role_takes_the_primary_label(role: str) -> None:
    assert not escalation_label_admitted(role, CLAUDE_PRIMARY_VLM_TRIGGER)


def test_the_arm_verification_role_is_named_and_in_the_arm_role_set() -> None:
    # R3-GEN-VERIFIER-SELECT: an internal role (no profile switch) sharing the arm's label.
    assert CLAUDE_PRIMARY_VERIFY_ROLE == "verification_primary"
    assert CLAUDE_PRIMARY_VERIFY_ROLE in CLAUDE_ESCALATION_CALL_ROLES
    assert set(CLAUDE_ARM_ROLES) == set(ARM_ROLES)


def test_the_route_a_role_is_named_in_the_arm_role_set_and_takes_the_arm_label_only() -> None:
    # R3-ROUTE-A-W2: an internal role (switched by the arm's own role) sharing the arm's label.
    assert CLAUDE_CONCEPT_SELECT_ROLE == "concept_select_primary"
    assert CLAUDE_CONCEPT_SELECT_ROLE in CLAUDE_ESCALATION_CALL_ROLES
    assert escalation_label_admitted(CLAUDE_CONCEPT_SELECT_ROLE, CLAUDE_PRIMARY_VLM_TRIGGER)
    assert not any(
        escalation_label_admitted(CLAUDE_CONCEPT_SELECT_ROLE, trigger)
        for trigger in FALLBACKS | {CLAUDE_COUNT_TRIGGER}
    )


# ----------------------------------------------------------------------------- the call label


def label(**updates: Any) -> MergedEscalation:
    values: dict[str, Any] = {
        "trigger": "primary_vlm_route",
        "local_failure": None,
        "claude_calls": 1,
        "repaired": False,
        "claude_failure": None,
    }
    values.update(updates)
    return MergedEscalation(**values)


def test_a_primary_label_names_no_local_failure() -> None:
    assert label().trigger == "primary_vlm_route"
    with pytest.raises(ValidationError):
        label(local_failure="provider_failure")


def test_a_repair_under_the_primary_label_is_the_second_call() -> None:
    assert label(claude_calls=2, repaired=True, repair_baseline="first_verdicts").repaired
    with pytest.raises(ValidationError):
        label(repaired=True, repair_baseline="first_verdicts")


def test_a_primary_label_agrees_with_a_claude_reply_only() -> None:
    check_escalation_label(label(), route="claude", applied=True, calls=1)
    check_escalation_label(
        label(claude_failure="claude_arm_window_exhausted", claude_calls=0),
        route=None,
        applied=False,
        calls=0,
    )
    # The arm has no local reply: a local route under its label is a contradiction.
    with pytest.raises(ValueError):
        check_escalation_label(label(), route="local", applied=True, calls=1)
    with pytest.raises(ValueError):
        check_escalation_label(
            label(claude_failure="provider_failure"), route="local", applied=True, calls=1
        )
    with pytest.raises(ValueError):
        check_escalation_label(None, route="claude", applied=True, calls=1)


# ----------------------------------------------------------------------------- the arm labels


def haiku(**updates: Any) -> VlmArm:
    values: dict[str, Any] = {
        "arm": ARM_HAIKU_PRIMARY,
        "authorizing_decision": "412",
        "arm_id": "haiku-test-arm",
        "window_ceiling": 60,
        "roles": (("merged_vlm", "claude-api", "claude-haiku-5-5"),),
    }
    values.update(updates)
    return VlmArm(**values)


def test_the_arm_vocabulary_is_closed_and_unlabelled_is_never_an_arm() -> None:
    assert ARM_LABELS == (ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE, ARM_UNLABELLED)
    assert (ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE) == ("haiku_primary", "default_route")
    with pytest.raises(ValueError):
        haiku(arm=ARM_UNLABELLED)
    with pytest.raises(ValueError):
        haiku(arm="qwen_local")


def test_only_the_haiku_arm_names_its_authorizing_decision() -> None:
    with pytest.raises(ValueError):
        haiku(authorizing_decision=None)
    with pytest.raises(ValueError):
        VlmArm(ARM_DEFAULT_ROUTE, "412", None, None, ())
    assert VlmArm(ARM_DEFAULT_ROUTE, None, None, None, ()).as_record()["arm"] == "default_route"


def test_the_haiku_record_carries_the_banner_the_decision_and_the_role_provider_table() -> None:
    record = haiku().as_record()

    assert (
        record["banner"]
        == ARM_HAIKU_BANNER
        == ("Haiku 5.5 primary VLM arm (decision 412), not Qwen 2B evidence")
    )
    assert (record["authorizing_decision"], record["window_ceiling"]) == ("412", 60)
    assert record["roles"] == [
        {"role": "merged_vlm", "provider": "claude-api", "model": "claude-haiku-5-5"}
    ]
    assert "banner" not in VlmArm(ARM_DEFAULT_ROUTE, None, None, None, ()).as_record()


@pytest.mark.parametrize(
    ("identity", "label_"),
    [
        ({}, ARM_UNLABELLED),
        ({"vlm_arm": ARM_HAIKU_PRIMARY}, ARM_HAIKU_PRIMARY),
        ({"vlm_arm": ARM_DEFAULT_ROUTE}, ARM_DEFAULT_ROUTE),
        ({"vlm_arm": ARM_UNLABELLED}, ARM_UNLABELLED),
    ],
)
def test_a_case_label_is_read_as_written_and_a_missing_one_is_legacy(
    identity: dict[str, Any], label_: str
) -> None:
    assert arm_of(identity) == label_


@pytest.mark.parametrize("bad", ["qwen_local", "Haiku_Primary", "", None, 3, ["haiku_primary"]])
def test_an_unknown_case_label_is_refused_not_inferred(bad: Any) -> None:
    with pytest.raises(ValueError):
        arm_of({"vlm_arm": bad})


def attribution(provider: str, *entries: str) -> dict[str, Any]:
    return {
        "planner_attribution": {"planner_provider": provider, "attempt_sequence": list(entries)}
    }


ARM_CALL = "escalation:normal:succeeded"


@pytest.mark.parametrize(
    ("row", "label_", "conflict"),
    [
        ({}, ARM_HAIKU_PRIMARY, None),
        ({"planner_attribution": None}, ARM_HAIKU_PRIMARY, None),
        (attribution("claude_haiku", ARM_CALL), ARM_HAIKU_PRIMARY, None),
        (
            attribution("claude_haiku", ARM_CALL, "escalation:repair:succeeded"),
            ARM_HAIKU_PRIMARY,
            None,
        ),
        # A failed arm job authored nothing and stays in the arm, whether or not it called Claude.
        (attribution("none"), ARM_HAIKU_PRIMARY, None),
        (attribution("none", "escalation:normal:provider_failure"), ARM_HAIKU_PRIMARY, None),
        # The route that planned the row decides its label, not the run's profile.
        (attribution("local", "local:normal:succeeded"), ARM_DEFAULT_ROUTE, "planner_not_claude"),
        (
            attribution("mixed", "local:normal:response_failure", ARM_CALL),
            ARM_DEFAULT_ROUTE,
            "planner_not_claude",
        ),
        (
            attribution("none", "local:normal:response_failure"),
            ARM_DEFAULT_ROUTE,
            "planner_not_claude",
        ),
        # Claude authored it, but not through the arm route (no normal escalation attempt).
        (attribution("claude_haiku"), ARM_DEFAULT_ROUTE, "route_not_primary"),
        (
            attribution("claude_haiku", "escalation:fallback:succeeded"),
            ARM_DEFAULT_ROUTE,
            "route_not_primary",
        ),
        (
            attribution("claude_haiku", "claude:normal:succeeded"),
            ARM_DEFAULT_ROUTE,
            "route_not_primary",
        ),
        ({"planner_attribution": "claude_haiku"}, ARM_DEFAULT_ROUTE, "planner_not_claude"),
        (
            {"planner_attribution": {"planner_provider": "claude_haiku"}},
            ARM_DEFAULT_ROUTE,
            "route_not_primary",
        ),
    ],
)
def test_a_haiku_rows_label_comes_from_the_route_that_planned_it(
    row: dict[str, Any], label_: str, conflict: str | None
) -> None:
    assert row_arm_label(haiku(), row) == (label_, conflict)
    assert arm_row_conflict(haiku(), row) == conflict


@pytest.mark.parametrize(
    ("row", "label_", "conflict"),
    [
        ({}, ARM_DEFAULT_ROUTE, None),
        (attribution("local", "local:normal:succeeded"), ARM_DEFAULT_ROUTE, None),
        (attribution("claude_haiku", "escalation:fallback:succeeded"), ARM_DEFAULT_ROUTE, None),
        # A default-route run cannot hold a row the arm route planned.
        (attribution("claude_haiku", ARM_CALL), ARM_HAIKU_PRIMARY, "route_is_primary"),
    ],
)
def test_the_default_route_cannot_hold_a_row_the_arm_route_planned(
    row: dict[str, Any], label_: str, conflict: str | None
) -> None:
    other = VlmArm(ARM_DEFAULT_ROUTE, None, None, None, ())

    assert row_arm_label(other, row) == (label_, conflict)


def test_every_closed_failure_code_has_a_row_in_the_cause_table() -> None:
    # F3 (sibling-vocabulary class): each closed Claude failure label that an escalation attempt
    # can carry must classify, so an arm job that ran out of window is never ``unclassified``.
    for code in PlannerEscalationFailureCode:
        key = f"escalation_{code.value}"
        assert key in LEDGER_CAUSE_TABLE, key
        assert classify_ledger_failure_cause(key) != "unclassified", key
    assert classify_ledger_failure_cause("escalation_arm_window_exhausted") == "prompt_or_system"


def test_the_budget_refusal_labels_map_one_to_one_onto_the_service_codes() -> None:
    budget_like = {
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
    }
    assert set(_BUDGET_CODES) == budget_like
    assert sorted(_BUDGET_CODES.values()) == [
        "claude_arm_window_exhausted",
        "claude_budget_exhausted",
        "claude_usd_budget_exhausted",
    ]
    assert set(PlannerEscalationFailureCode) - budget_like == {
        PlannerEscalationFailureCode.OUTPUT_TRUNCATED
    }


def evidence(attempt: PlannerAttemptKind, trigger: str) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id="claude-api",
        model_id="claude-haiku-5-5",
        attempt=attempt,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        escalation_trigger=trigger,  # type: ignore[arg-type]
    )


def test_the_arm_call_is_a_normal_attempt_and_no_other_label_may_be() -> None:
    for kind in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR):
        evidence(kind, "primary_vlm_route")
    for kind in (PlannerAttemptKind.FALLBACK, PlannerAttemptKind.REEVALUATION):
        with pytest.raises(ValidationError):
            evidence(kind, "primary_vlm_route")
    for trigger in sorted(FALLBACKS):
        for kind in (PlannerAttemptKind.FALLBACK, PlannerAttemptKind.REPAIR):
            evidence(kind, trigger)
        with pytest.raises(ValidationError):
            evidence(PlannerAttemptKind.NORMAL, trigger)


# ----------------------------------------------------------------------------- the role table

CELL = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", fullmatch=True)


def test_a_case_without_a_role_table_has_none() -> None:
    assert arm_roles_of({}) is None
    assert arm_roles_of({"vlm_arm": ARM_HAIKU_PRIMARY}) is None


@given(
    rows=st.lists(
        st.tuples(CELL, CELL, st.one_of(st.none(), CELL)), min_size=1, max_size=8, unique=True
    )
)
def test_property_a_recorded_role_table_round_trips_as_written(
    rows: list[tuple[str, str, str | None]],
) -> None:
    identity = {
        "vlm_roles": [
            {"role": role, "provider": prov, "model": model} for role, prov, model in rows
        ]
    }

    assert arm_roles_of(identity) == tuple(rows)


@given(
    cell=st.text(max_size=70).filter(
        lambda text: (
            not (1 <= len(text) <= 64 and text.isascii() and text[0].isalnum())
            or any(
                char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:-"
                for char in text
            )
        )
    )
)
def test_property_a_cell_outside_the_identifier_shape_is_refused(cell: str) -> None:
    for field in ("role", "provider", "model"):
        row = {"role": "merged_vlm", "provider": "claude-api", "model": "claude-haiku-5-5"}
        row[field] = cell
        with pytest.raises(ValueError):
            arm_roles_of({"vlm_roles": [row]})
