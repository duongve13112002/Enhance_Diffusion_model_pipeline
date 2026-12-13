"""CPU tests of decision 306a: counted removals of one target merge into one removal.

Plans are application-assembled from labelled ledger and verdict fixtures, SAM sets are
synthetic one-pixel columns and count readings are test-only records; no model runs.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import (
    COUNT_REMOVAL_SAME_ENTITY,
    AuditPlan,
    EditOperationKind,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.count_observation import (
    CountBound,
    CountDirection,
    CountObservation,
    effective_change,
)
from image_correction.count_removal import (
    CountBinding,
    CountRemovalError,
)
from image_correction.language_fields import CountReading
from image_correction.observation_audit import EditProposal, assemble_audit_plan
from image_correction.requirement_ledger import RequirementLedger
from image_correction.visual_composition import _count_fields
from image_correction.visual_verifier import VerificationRequirementInput
from tests.support.count_model_context import (  # noqa: F401
    count_bindings,
    explicit_count_models,
    remember_model_ledger,
    removal_task,
)
from tests.support.field_readings import (
    attested_change,
    bare,
    count_check_status,
    fielded_ledger,
    observe_count,
    removal_attested,
)
from tests.unit.test_count_removal import COUNT_REGION, KEEP, SIDE, column_masks, sam_candidates
from tests.unit.test_edit_batching import examples
from tests.unit.test_missing_object_placement import (
    SAT,
    WRONG,
    make_ledger,
    validate_plan,
    verdicts,
)

NUMBERS = {1: "one", 2: "two", 3: "three"}
CUPS = ("cups",)


def removal_text(k: int) -> str:
    return f"Remove {NUMBERS[k]} of the cups"


def proposal(k: int, target: str = "cups") -> EditProposal:
    return EditProposal(
        "existing_object", target, EditOperationKind.REMOVE, "Remove cups.", k, target_quote=target
    )


def ledger_for(
    items: list[tuple[str, str]],
    *,
    readings: dict[int, CountReading],
    participants: dict[int, tuple[int, ...]] | None = None,
) -> tuple[RequirementLedger, str]:
    # An ENTITY item binds inside its COUNT excerpt ("two cups"), never as its own clause.
    prompt = ", ".join([*(text for kind, text in items if kind != "entity"), KEEP[1]])
    # Fielded: the checked readings a planner would have stated (test-only oracle).
    ledger = make_ledger(prompt, [*items, KEEP], max_excerpt_units=8, participants=participants)
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={ledger.requirements[index].id: reading for index, reading in readings.items()},
        max_quote_characters=64,
    )
    remember_model_ledger(ledger)
    return ledger, prompt


def assemble(ledger: RequirementLedger, removals: dict[int, EditProposal]) -> dict[str, Any]:
    states = tuple(WRONG if index in removals else SAT for index in range(len(ledger.requirements)))
    return assemble_audit_plan(ledger=ledger, verdicts=verdicts(*states), proposals=removals)


def merged_plan(ks: tuple[int, ...] = (1, 2)) -> tuple[AuditPlan, RequirementLedger]:
    ledger, prompt = ledger_for(
        [("attribute", removal_text(k)) for k in ks],
        readings={
            index: CountReading("removed", k, None, "single", False, "cups")
            for index, k in enumerate(ks)
        },
    )
    payload = assemble(ledger, {index: proposal(k) for index, k in enumerate(ks)})
    return validate_plan(payload, prompt), ledger


def task(plan: AuditPlan, instances: int) -> Any:
    candidates = sam_candidates(column_masks(instances))
    return removal_task(
        plan,
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )


def test_two_t2_removals_of_one_target_are_one_counted_removal() -> None:
    plan, ledger = merged_plan()
    ids = [item.id for item in ledger.requirements]
    assert [(item.id, item.sam_text, item.selection_count) for item in plan.regions] == [
        (COUNT_REGION, "cups", 3)
    ]
    assert [(item.id, item.requirement_ids) for item in plan.edits] == [
        ("edit_requirement_0", (ids[0], ids[1]))
    ]
    selection = task(plan, 5)
    assert (selection.requirement_id, selection.selection_count) == (ids[0], 3)
    assert selection.payload["requirement"] == f"{removal_text(1)}\n{removal_text(2)}"
    # Neither member is kept; the other requirement still is.
    assert selection.payload["keep_requirements"] == [KEEP[1]]
    assert task(plan, 5).request_sha256 == selection.request_sha256
    merged = CountBinding(CUPS, True, 3, COUNT_REGION, -3, ids[0])
    assert bare(count_bindings(plan)) == {ids[0]: merged, ids[1]: merged}


def test_a_merged_k_that_removes_every_instance_is_refused_by_name() -> None:
    plan, _ = merged_plan()
    with pytest.raises(CountRemovalError, match="count_removal_not_surplus"):
        task(plan, 3)
    assert task(plan, 4).selection_count == 3


def test_a_merged_k_the_member_texts_do_not_sum_to_is_refused() -> None:
    plan, _ = merged_plan()
    region = plan.regions[0].model_copy(update={"selection_count": 4})
    tampered = plan.model_copy(update={"regions": (region,)})
    with pytest.raises(CountRemovalError, match="count_removal_count_mismatch"):
        task(tampered, 6)
    # The verifier binding is withheld as well, so no member reads a count.
    assert not count_bindings(tampered)


def test_a_total_and_a_change_of_one_target_stay_refused_by_name() -> None:
    ledger, _ = ledger_for(
        [("count", "two cups"), ("entity", "two cups"), ("attribute", removal_text(1))],
        participants={0: (1,)},
        readings={
            0: CountReading("total", 2, None, "single", False, "cups"),
            2: CountReading("removed", 1, None, "single", False, "cups"),
        },
    )
    payload = assemble(ledger, {0: proposal(1), 2: proposal(1)})
    assert (payload["recommendation"], payload["edits"]) == ("review", [])
    assert payload["open_questions"] == [
        f"Requirement {ledger.requirements[index].id} asks for a counted removal of a "
        f"target another counted removal names ({COUNT_REMOVAL_SAME_ENTITY})."
        for index in (0, 2)
    ]


def test_compatibility_spelling_cannot_supply_missing_model_target_identity() -> None:
    # Different model labels provide no declaration that their physical targets coincide.
    ledger, prompt = ledger_for(
        [("attribute", removal_text(1)), ("attribute", removal_text(2))],
        readings={
            0: CountReading("removed", 1, None, "single", False, "cups"),
            1: CountReading("removed", 2, None, "single", False, "cups"),
        },
    )
    fullwidth = EditProposal(
        "existing_object",
        " \uff23\uff35\uff30\uff33 ",
        EditOperationKind.REMOVE,
        "Remove cups.",
        2,
        target_quote="cups",
    )
    payload = assemble(ledger, {0: proposal(1), 1: fullwidth})
    plan = validate_plan(payload, prompt)
    assert payload["recommendation"] == "review"
    assert not plan.regions and not plan.edits
    assert len(payload["open_questions"]) == 2
    assert all(COUNT_REMOVAL_SAME_ENTITY in question for question in payload["open_questions"])


@settings(max_examples=examples(60), deadline=None)
@given(
    ks=st.lists(st.sampled_from(sorted(NUMBERS)), min_size=2, max_size=3, unique=True),
    total=st.booleans(),
)
def test_removals_of_one_target_merge_exactly_when_all_are_changes_property(
    ks: list[int], total: bool
) -> None:
    # Decision 130 invariant (306a): one cluster of same-target removals is one counted
    # removal of the summed k exactly when every member is a T2 change; with a COUNT total
    # among them every member is named and no edit is planned.
    texts = [removal_text(k) for k in ks]
    items = [("attribute", text) for text in texts]
    if total:
        # The total leads the prompt so its ENTITY binds inside "two cups".
        texts[0] = "two cups"
        items[0:1] = [("count", "two cups"), ("entity", "two cups")]
    positions = [0, *range(2, len(items))] if total else list(range(len(items)))
    readings = {
        position: CountReading("removed", k, None, "single", False, "cups")
        for position, k in zip(positions, ks, strict=True)
    }
    if total:
        readings[0] = CountReading("total", 2, None, "single", False, "cups")
    ledger, prompt = ledger_for(items, readings=readings, participants={0: (1,)} if total else {})
    payload = assemble(
        ledger, {position: proposal(k) for position, k in zip(positions, ks, strict=True)}
    )
    ids = [ledger.requirements[position].id for position in positions]
    if total:
        assert (payload["recommendation"], payload["edits"]) == ("review", [])
        assert [item.split(" asks")[0] for item in payload["open_questions"]] == [
            f"Requirement {item}" for item in ids
        ]
        return
    plan = validate_plan(payload, prompt)
    (region,) = [item for item in plan.regions if item.selection is RegionSelection.COUNT]
    (edit,) = plan.edits
    assert (region.selection_count, edit.requirement_ids) == (sum(ks), tuple(ids))
    bindings = count_bindings(plan)
    assert {
        key: (value.removed, value.merged_change, value.lead) for key, value in bindings.items()
    } == {item: (sum(ks), -sum(ks), ids[0]) for item in ids}
    assert task(plan, sum(ks) + 1).selection_count == sum(ks)
    with pytest.raises(CountRemovalError, match="count_removal_not_surplus"):
        task(plan, sum(ks))


def _with_members(plan: AuditPlan, ids: tuple[str, ...]) -> dict[str, Any]:
    data = plan.model_dump(mode="json")
    data["edits"][0]["requirement_ids"] = list(ids)
    return data


def test_a_merged_edit_admits_only_distinct_t2_members() -> None:
    plan, ledger = merged_plan()
    prompt = ", ".join([removal_text(1), removal_text(2), KEEP[1]])
    first, second, keep = (item.id for item in ledger.requirements)
    message = "a count removal addresses one non-negative requirement or merges removals"
    with pytest.raises(ValidationError, match="must be unique"):
        validate_plan(_with_members(plan, (first, first)), prompt)
    negative = _with_members(plan, (first, second))
    negative["requirements"][1]["kind"] = RequirementKind.NEGATIVE.value
    with pytest.raises(ValidationError, match=message):
        validate_plan(negative, prompt)
    counted = _with_members(plan, (first, second))
    counted["requirements"][1]["kind"] = RequirementKind.COUNT.value
    with pytest.raises(ValidationError):
        validate_plan(counted, prompt)
    # A member whose text is no removal leaves both members unbound for the verifier.
    other = _with_members(plan, (first, keep))
    other["requirements"][1]["status"] = RequirementStatus.SATISFIED.value
    other["requirements"][2]["status"] = RequirementStatus.VIOLATED.value
    assert not count_bindings(validate_plan(other, prompt))


def member_reading(
    text: str, k: int, *, observed: int = 2, source: int = 5, merged: int | None = -3
) -> CountObservation:
    return observe_count(
        text,
        CountBound.RELATIVE,
        k,
        observed,
        CUPS,
        source,
        merged,
        reading=CountReading("removed", 1, None, "single", False, "cups"),
    )


def test_a_member_reading_types_its_own_number_against_the_merged_total() -> None:
    reading = member_reading(removal_text(1), 1)
    assert (reading.typed, reading.direction, reading.change, reading.merged_change) == (
        True,
        CountDirection.MATCH,
        -1,
        -3,
    )
    satisfied = RequirementStatus.SATISFIED
    intent = CountReading("removed", 1, None, "single", False, "cups")
    assert (
        count_check_status(satisfied, removal_text(1), reading, CUPS, -3, reading=intent)
        is satisfied
    )
    assert attested_change(removal_text(1), reading, CUPS, -3, reading=intent) == -3
    binding = CountBinding(CUPS, True, 3, COUNT_REGION, -3, "q-1", fields=True, reading=intent)
    assert removal_attested(removal_text(1), reading, binding, 5)
    # The reply naming the merged number instead of its own is untyped.
    assert not member_reading(removal_text(1), 3).typed


@pytest.mark.parametrize(
    "reading,merged",
    [
        # Only this member's own change shows (5 - 1).
        (member_reading(removal_text(1), 1, observed=4), -3),
        # A kept instance was lost too (5 - 4).
        (member_reading(removal_text(1), 1, observed=1), -3),
        # A record without the merged change, checked against the merged binding.
        (member_reading(removal_text(1), 1, observed=4, merged=None), -3),
        # A merged record checked as a single removal.
        (member_reading(removal_text(1), 1), None),
    ],
)
def test_a_member_reading_short_of_the_merged_total_fails_closed(
    reading: CountObservation, merged: int | None
) -> None:
    unverifiable = RequirementStatus.UNVERIFIABLE
    status = count_check_status(RequirementStatus.SATISFIED, removal_text(1), reading, CUPS, merged)
    assert status is unverifiable
    assert attested_change(removal_text(1), reading, CUPS, merged) is None
    binding = CountBinding(CUPS, True, 3, COUNT_REGION, merged, "q-1")
    assert not removal_attested(removal_text(1), reading, binding, 5)


@settings(max_examples=examples(100), deadline=None)
@given(
    change=st.integers(-5, 5),
    merged=st.one_of(st.none(), st.integers(-8, 3)),
)
def test_effective_change_property(change: int, merged: int | None) -> None:
    # A merged change replaces a removal's own change only when it removes strictly more.
    effective = effective_change(change, merged)
    if merged is None:
        assert effective == change
    elif merged < change < 0:
        assert effective == merged
    else:
        assert effective is None


def test_a_merged_change_belongs_to_a_relative_removal_member_only() -> None:
    with pytest.raises(ValidationError, match="merged change"):
        CountObservation(
            form=CountBound.EXACT,
            requested=2,
            observed=2,
            typed=False,
            direction=CountDirection.MATCH,
            delta=0,
            merged_change=-3,
        )
    # A forged record whose merged change removes no more than the member's own.
    forged = member_reading(removal_text(1), 1).model_dump() | {"merged_change": -1}
    with pytest.raises(ValidationError, match="merged change"):
        CountObservation.model_validate(forged)
    # An unread member text never carries the merged change.
    assert (
        observe_count(
            "Remove another cup", CountBound.RELATIVE, 1, 2, CUPS, 5, -3, reading=None
        ).merged_change
        is None
    )


def test_the_verifier_row_carries_the_merged_change_of_a_member_only() -> None:
    merged = CountBinding(CUPS, True, 3, COUNT_REGION, -3, "q-1")
    text = removal_text(1)
    fields = _count_fields({"q-2": merged}, {"q-2": text}, "q-2", text)
    assert fields["count_merged_change"] == -3
    row = VerificationRequirementInput(
        requirement_id="q-2", kind=RequirementKind.ATTRIBUTE, text=text, mandatory=True, **fields
    )
    assert row.model_dump(mode="json")["count_merged_change"] == -3
    single = _count_fields(
        {"q-2": CountBinding(CUPS, True, 1, COUNT_REGION)}, {"q-2": text}, "q-2", text
    )
    assert "count_merged_change" not in single
    with pytest.raises(ValidationError, match="count_merged_change"):
        VerificationRequirementInput(
            requirement_id="q-2",
            kind=RequirementKind.ATTRIBUTE,
            text=text,
            mandatory=True,
            count_merged_change=-3,
        )


# The synthetic ledger builder registers explicit model fields by requirement ID.
pytestmark = pytest.mark.usefixtures("explicit_count_models")
