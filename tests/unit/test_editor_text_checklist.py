"""``exclude_changed_from_keep``: no keep line names a requirement the edit changes.

Plans of the tracked cases come from the real assembler over hand-built planner replies (labelled
doubles, never live evidence). The property test builds typed plans directly.
"""

from __future__ import annotations

import unicodedata
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    EditOperation,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    Requirement,
    RequirementKind,
    RequirementSource,
    RequirementStatus,
)
from image_correction.correction_pipeline import _request_binding_problem, _withheld_kwargs
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MaskTransport, RequirementDisposition
from image_correction.editor_projection import (
    EditorTextPlan,
    UnboundPreservationError,
    editor_preservation,
    editor_requirements,
    preservation_bindings,
)
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.observation_audit import EditProposal
from image_correction.support_assembly import SupportStatus, assemble_correction_pipeline_input
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.test_removal_change_kinds import SAT, WRONG, gate, plan
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask, _request

CLEANED = EditorTextPlan(sentence=None, user_image_ids=())
# (prompt, edited noun, its wanted colour, an unrelated kept noun); one row per language.
RECOLOUR = [
    ("A red scarf, a wooden table", "scarf", "red", "a wooden table"),
    ("Khăn màu đỏ, một cái bàn gỗ", "Khăn", "màu đỏ", "một cái bàn gỗ"),
    ("Una bufanda roja, una mesa", "bufanda", "roja", "una mesa"),
]


def recolour_plan(prompt: str, noun: str, colour: str, other: str) -> AuditPlan:
    trusted = model_ledger(
        prompt,
        [
            model_item(prompt, noun, "entity", change_kind="object_add"),
            model_item(prompt, colour, "attribute", change_kind="attribute", depends_on=(0,)),
            model_item(prompt, other, "entity", change_kind="object_add"),
        ],
        edit_instruction=True,
    )
    proposal = EditProposal(
        "existing_object",
        noun,
        EditOperationKind.ATTRIBUTE,
        f"{noun}: {colour}",
        selection=RegionSelection.ONE,
    )
    # The ledger orders its rows by position in the prompt, not by reply order.
    edited = next(i for i, row in enumerate(trusted.requirements) if row.text == colour)
    states = tuple(WRONG if i == edited else SAT for i in range(3))
    return plan(trusted, prompt, {edited: proposal}, states, gate(trusted))


def prompt_of(audited: AuditPlan, text: EditorTextPlan | None, projection: str) -> str:
    return compile_flux_plan_prompt(
        audited,
        projection=projection,
        mask_transport=MaskTransport.NONE,
        reference_tag_style="qwen_angle" if projection.startswith("qwen") else None,
        editor_text=text,
    )


def keep_lines(prompt: str, header: str) -> list[str]:
    return [line for line in prompt.partition(header)[2].splitlines() if line.startswith("- ")]


@pytest.mark.parametrize("projection", ["flux_reference_compact_v2", "qwen_image_indexed_v1"])
@pytest.mark.parametrize(("prompt", "noun", "colour", "other"), RECOLOUR)
def test_the_edited_object_leaves_the_keep_list_and_no_line_repeats(
    prompt: str, noun: str, colour: str, other: str, projection: str
) -> None:
    audited = recolour_plan(prompt, noun, colour, other)
    today = prompt_of(audited, None, projection)
    cleaned = prompt_of(audited, CLEANED, projection)

    before = keep_lines(today, "Keep these unchanged in ")
    assert any(noun in line for line in before)
    assert len(before) != len(set(before))
    after = keep_lines(cleaned, "Keep these unchanged in ")
    assert after[:-1] == [f"- {other}"]
    # Everything before the keep list is untouched.
    assert cleaned.partition("Keep these")[0] == today.partition("Keep these")[0]


def test_the_omitted_rows_stay_with_the_verifier_and_the_binding_is_rebuilt() -> None:
    audited = recolour_plan(*RECOLOUR[0])
    digest = canonical_plan_sha256(audited)
    base = _request()
    assert base.evidence is not None
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(
        replace(
            base,
            reviewed_plan=ReviewedPlanReplay(
                plan=audited,
                provenance=base.reviewed_plan.provenance.model_copy(update={"plan_sha256": digest}),
            ),
            evidence=replace(base.evidence, plan_sha256=digest),
        ),
        executor,
    )
    plain, cleaned = (
        assemble_correction_pipeline_input(
            replace(request, editor_text=text),
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
        for text in (None, CLEANED)
    )
    assert plain.edit_request is not None, plain.support_reason_code
    assert cleaned.edit_request is not None, cleaned.support_reason_code
    ids = {row.text: row.id for row in audited.requirements}
    sent = {row.requirement_id for row in cleaned.edit_request.requirements}
    assert {row.requirement_id for row in plain.edit_request.requirements} == set(ids.values())
    assert sent == {ids["red"], ids["a wooden table"]}
    # The verifier still gets every row, and is told which one the editor was not sent.
    assert cleaned.requirements == plain.requirements
    assert cleaned.preservation_goals == plain.preservation_goals
    assert _withheld_kwargs(cleaned)["withheld_requirement_ids"] == (ids["scarf"],)
    assert _request_binding_problem(cleaned, cleaned.edit_request) is None
    assert (
        _request_binding_problem(cleaned, plain.edit_request) == "edit_request_requirement_mismatch"
    )


def test_a_legacy_goal_without_provenance_is_refused_by_name() -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(_request(legacy_preservation=True), executor)
    work = assemble_correction_pipeline_input(
        replace(request, editor_text=CLEANED),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "editor_preservation_provenance_unbound"


# ------------------------------------------------------------------------------- the invariant

NFC_NAME = "café table"
TEXTS = ("scarf", "red", NFC_NAME, unicodedata.normalize("NFD", NFC_NAME), "khăn", "no cup", "hat")
KINDS = (RequirementKind.ENTITY, RequirementKind.ATTRIBUTE, RequirementKind.NEGATIVE)


@st.composite
def edited_plans(draw: st.DrawFn) -> tuple[AuditPlan, tuple[EditOperation, ...]]:
    count = draw(st.integers(min_value=1, max_value=6))
    violated = draw(st.sets(st.integers(0, count - 1), min_size=1, max_size=count))
    rows = []
    for index in range(count):
        depends_on = draw(st.sets(st.integers(0, index - 1))) if index else set()
        kind = draw(st.sampled_from(KINDS))
        absent = kind is RequirementKind.NEGATIVE and index not in violated
        rows.append(
            Requirement(
                id=f"q{index}",
                kind=kind,
                text=draw(st.sampled_from(TEXTS)),
                source=RequirementSource(kind="user_prompt", ref="original_prompt", span="x"),
                depends_on=tuple(f"q{item}" for item in sorted(depends_on)),
                status=(
                    RequirementStatus.VIOLATED if index in violated else RequirementStatus.SATISFIED
                ),
                evidence="Seen.",
                observation_type=(
                    ObservationType.NOT_OBSERVED if absent else ObservationType.VISIBLE
                ),
            )
        )
    # The assembler's own goal rule: one goal per kept text, plus one goal that names no row.
    goals: dict[str, list[str]] = {"The horizon stays level.": []}
    for row in rows:
        if row.status is RequirementStatus.SATISFIED and row.kind is not RequirementKind.NEGATIVE:
            goals.setdefault(row.text, []).append(row.id)
    edits = tuple(
        EditOperation(
            id=f"e{index}",
            requirement_ids=(f"q{index}",),
            operation=draw(
                st.sampled_from((EditOperationKind.ATTRIBUTE, EditOperationKind.REMOVE))
            ),
            target_entity_ids=("t",),
            region_ids=("r",),
            reference_ids=(),
            change_instruction="Change it.",
            preserve_content=tuple(goals),
            preserve_requirement_ids=tuple(tuple(ids) for ids in goals.values()),
        )
        for index in sorted(violated)
    )
    audited = AuditPlan.model_construct(
        requirements=tuple(rows), edits=edits, regions=(), entities=(), edit_job="edit-v1"
    )
    sent = tuple(edit for edit in edits if draw(st.booleans())) or edits
    return audited, sent


def reached_texts(audited: AuditPlan, sent: tuple[EditOperation, ...]) -> set[str]:
    """Independent oracle: the NFC texts of every row the sent edits change, by a fixpoint."""

    changed = {identifier for edit in sent for identifier in edit.requirement_ids}
    for _ in audited.requirements:
        changed |= {
            dependency
            for row in audited.requirements
            if row.id in changed
            for dependency in row.depends_on
        }
    return {
        unicodedata.normalize("NFC", row.text) for row in audited.requirements if row.id in changed
    }


@given(edited_plans())
def test_property_no_changed_requirement_is_in_a_keep_line_and_no_row_is_lost(
    case: tuple[AuditPlan, tuple[EditOperation, ...]],
) -> None:
    audited, sent = case
    try:
        rows, omitted = editor_requirements(audited, sent, exclude_changed=True)
    except ValueError:
        assume(False)
        raise
    bindings, _ = preservation_bindings(audited.edits)
    goals = editor_preservation(bindings, omitted, audited, sent, exclude_changed=True)
    kept = {row.requirement_id for row in rows}
    by_id: dict[str, Any] = {row.id: row for row in audited.requirements}
    protected = [
        unicodedata.normalize("NFC", by_id[row.requirement_id].text)
        for row in rows
        if row.disposition is RequirementDisposition.PROTECT
    ]
    goal_texts = [unicodedata.normalize("NFC", goal.text) for goal in goals]

    assert reached_texts(audited, sent).isdisjoint([*protected, *goal_texts])
    assert len({*protected, *goal_texts}) == len(protected) + len(goal_texts)
    assert "The horizon stays level." in goal_texts
    # Every row is either sent or handed to the verifier as omitted, and each repair is sent.
    assert kept | omitted == by_id.keys() and kept.isdisjoint(omitted)
    assert {identifier for edit in sent for identifier in edit.requirement_ids} <= kept


def test_an_unbound_goal_that_repeats_no_row_is_refused() -> None:
    audited = recolour_plan(*RECOLOUR[0])
    edits = tuple(
        edit.model_copy(update={"preserve_requirement_ids": None}) for edit in audited.edits
    )
    bindings, _ = preservation_bindings(edits)
    _, omitted = editor_requirements(audited, edits, exclude_changed=True)
    # Each goal repeats a requirement row, so nothing is left to classify.
    assert editor_preservation(bindings, omitted, audited, edits, exclude_changed=True) == ()
    stray = (bindings[0].model_copy(update={"text": "The sky."}),)
    with pytest.raises(UnboundPreservationError):
        editor_preservation(stray, omitted, audited, edits, exclude_changed=True)
