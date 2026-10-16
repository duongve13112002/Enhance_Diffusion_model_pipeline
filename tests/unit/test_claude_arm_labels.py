"""The decision-412 labels: role/trigger pairing, the escalation label and the arm vocabulary.

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 5 (evidence
labels). Pure functions and models; no ledger, route or network. Invariant under test: a Claude
call carries exactly the label of its role, so a Haiku-arm call can never be recorded as a
fallback, a count or a Qwen outcome, and the arm vocabulary is closed.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_settings import (
    CLAUDE_COUNT_ROLE,
    CLAUDE_COUNT_TRIGGER,
    CLAUDE_ESCALATION_CALL_ROLES,
    CLAUDE_ESCALATION_TRIGGERS,
    CLAUDE_PRIMARY_VLM_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    escalation_label_admitted,
)
from image_correction.merged_concept_evidence import MergedEscalation, check_escalation_label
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
)

FALLBACKS = {"per_request", "failure_rate_window"}


def test_the_names_of_the_new_role_and_label_are_the_documented_ones() -> None:
    assert CLAUDE_PRIMARY_VLM_ROLE == "merged_vlm_primary"
    assert CLAUDE_PRIMARY_VLM_TRIGGER == "primary_vlm_route"
    assert CLAUDE_PRIMARY_VLM_ROLE in CLAUDE_ESCALATION_CALL_ROLES
    assert CLAUDE_PRIMARY_VLM_TRIGGER in CLAUDE_ESCALATION_TRIGGERS


@given(
    role=st.sampled_from([*CLAUDE_ESCALATION_CALL_ROLES, "other", "", "MERGED_VLM_PRIMARY"]),
    trigger=st.sampled_from([*CLAUDE_ESCALATION_TRIGGERS, "other", "", "Primary_VLM_Route"]),
)
def test_property_a_label_is_admitted_exactly_by_the_closed_pairing_table(
    role: str, trigger: str
) -> None:
    # An independent oracle: each primary role takes only its own label; every other role takes
    # only the two decision-236 labels; anything outside the closed vocabularies takes nothing.
    if role not in CLAUDE_ESCALATION_CALL_ROLES or trigger not in CLAUDE_ESCALATION_TRIGGERS:
        expected = False
    elif role == CLAUDE_COUNT_ROLE:
        expected = trigger == CLAUDE_COUNT_TRIGGER
    elif role == CLAUDE_PRIMARY_VLM_ROLE:
        expected = trigger == CLAUDE_PRIMARY_VLM_TRIGGER
    else:
        expected = trigger in FALLBACKS
    assert escalation_label_admitted(role, trigger) is expected


@pytest.mark.parametrize("trigger", sorted(FALLBACKS | {CLAUDE_COUNT_TRIGGER}))
def test_the_primary_role_never_takes_another_roles_label(trigger: str) -> None:
    assert not escalation_label_admitted(CLAUDE_PRIMARY_VLM_ROLE, trigger)


@pytest.mark.parametrize(
    "role", [role for role in CLAUDE_ESCALATION_CALL_ROLES if role != CLAUDE_PRIMARY_VLM_ROLE]
)
def test_no_other_role_takes_the_primary_label(role: str) -> None:
    assert not escalation_label_admitted(role, CLAUDE_PRIMARY_VLM_TRIGGER)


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
        "window_ceiling": 40,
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
    assert (record["authorizing_decision"], record["window_ceiling"]) == ("412", 40)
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


@pytest.mark.parametrize(
    ("row", "conflict"),
    [
        ({}, None),
        ({"planner_attribution": None}, None),
        ({"planner_attribution": {"planner_provider": "claude_haiku"}}, None),
        ({"planner_attribution": {"planner_provider": "none"}}, None),
        ({"planner_attribution": {"planner_provider": "local"}}, "planner_not_claude"),
        ({"planner_attribution": {"planner_provider": "mixed"}}, "planner_not_claude"),
        ({"planner_attribution": "claude_haiku"}, "planner_not_claude"),
    ],
)
def test_a_haiku_row_authored_by_another_planner_is_a_conflict(
    row: dict[str, Any], conflict: str | None
) -> None:
    assert arm_row_conflict(haiku(), row) == conflict


def test_the_default_route_makes_no_claim_a_row_can_contradict() -> None:
    other = VlmArm(ARM_DEFAULT_ROUTE, None, None, None, ())

    assert (
        arm_row_conflict(other, {"planner_attribution": {"planner_provider": "claude_haiku"}})
        is None
    )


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
