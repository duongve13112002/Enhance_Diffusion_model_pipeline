"""n7fix (R-261, R-259): a counted removal never asks to keep the entity it takes instances from.

lr779-edit-cnt-02-r9 ("Remove one of the birds from the wire.") sent FLUX "Remove: one of the
birds" and "Preserve: birds" in one prompt and kept all five birds. These tests build the real
compact FLUX prompt from an assembled plan, so the contradiction is checked in the text itself.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    RegionSelection,
    RequirementKind,
)
from image_correction.editor_contracts import MaskTransport
from image_correction.editor_projection import editor_requirements
from image_correction.flux_correction_prompt import FLUX_CORRECTION_PROJECTION
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.language_fields import CountReading as ModelCountReading
from image_correction.observation_audit import EditProposal, assemble_audit_plan
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import counted_removal_source_ids
from tests.support.count_model_context import (  # noqa: F401
    explicit_count_models,
    remember_model_ledger,
)
from tests.support.field_readings import fielded_ledger
from tests.unit.test_missing_object_placement import (
    SAT,
    WRONG,
    make_ledger,
    validate_plan,
    verdicts,
)

pytestmark = pytest.mark.usefixtures("explicit_count_models")
PROMPT = "Remove one of the birds from the wire."
BIRDS = "birds"
WIRE = "the wire"
REMOVAL = EditProposal(
    "existing_object",
    BIRDS,
    EditOperationKind.REMOVE,
    "Remove one bird.",
    1,
    target_quote=BIRDS,
)


def cnt02_ledger() -> RequirementLedger:
    ledger = make_ledger(
        PROMPT,
        [("count", "one of the birds"), ("entity", BIRDS), ("entity", WIRE)],
        max_excerpt_units=8,
        participants={0: (1,)},
        # The change kinds the planner gave the recorded cnt-02 ledger.
        change_kinds={0: "object_remove", 1: "object_remove", 2: "attribute"},
    )
    result = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading("removed", 1, None, "single", False, BIRDS)
        },
        max_quote_characters=64,
    )
    remember_model_ledger(result)
    return result


def build_plan(
    proposals: dict[int, EditProposal], states: tuple[tuple[object, object], ...]
) -> AuditPlan:
    ledger = cnt02_ledger()
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts(*states),  # type: ignore[arg-type]
        proposals=proposals,
    )
    return validate_plan(payload, PROMPT)


def flux_text(plan: AuditPlan) -> str:
    return compile_flux_plan_prompt(
        plan, projection=FLUX_CORRECTION_PROJECTION, mask_transport=MaskTransport.NATIVE_MASK
    )


def preserve_lines(text: str) -> list[str]:
    block = text.split("Preserve:\n", 1)[1].split("\nMatch the SOURCE", 1)[0]
    return [line.removeprefix("- ") for line in block.splitlines()]


def test_cnt02_prompt_removes_birds_without_asking_to_preserve_them() -> None:
    plan = build_plan({0: REMOVAL}, (WRONG, SAT, SAT))
    assert plan.regions[0].selection is RegionSelection.COUNT
    text = flux_text(plan)
    # The removal is stated, the kept entity is the wire only.
    assert "Remove: one of the birds" in text
    assert preserve_lines(text) == [WIRE]
    assert BIRDS not in preserve_lines(text)
    # The plan's own goal list agrees (it is what the verifier freezes).
    assert [item for edit in plan.edits for item in edit.preserve_content] == [WIRE]
    # The entity stays a plan requirement the post-edit check still judges.
    assert BIRDS in {item.text for item in plan.requirements}


def test_the_editor_projection_alone_drops_the_entity_from_a_stored_goal_list() -> None:
    # A plan stored with the entity among its goals (assembled before n7fix) projects the same.
    plan = build_plan({0: REMOVAL}, (WRONG, SAT, SAT))
    birds_id = next(item.id for item in plan.requirements if item.text == BIRDS)
    edit = plan.edits[0]
    stored = plan.model_copy(
        update={
            "edits": (
                edit.model_copy(
                    update={
                        "preserve_content": (*edit.preserve_content, BIRDS),
                        "preserve_requirement_ids": (
                            *(edit.preserve_requirement_ids or ()),
                            (birds_id,),
                        ),
                    }
                ),
            )
        }
    )
    assert BIRDS in stored.edits[0].preserve_content
    assert birds_id not in {
        item.requirement_id for item in editor_requirements(stored, stored.edits)[0]
    }
    assert preserve_lines(flux_text(stored)) == [WIRE]


def test_an_edit_without_a_counted_removal_still_preserves_the_entity() -> None:
    # Sibling form: an ordinary one-instance edit keeps every satisfied entity as before.
    other = EditProposal(
        "existing_object",
        BIRDS,
        EditOperationKind.ATTRIBUTE,
        "Make the bird blue.",
        selection=RegionSelection.ONE,
    )
    plan = build_plan({0: other}, (WRONG, SAT, SAT))
    assert plan.regions[0].selection is RegionSelection.ONE
    assert BIRDS in preserve_lines(flux_text(plan))


def test_a_counted_removal_beside_another_edit_drops_the_entity_for_the_one_prompt() -> None:
    # The prompt has one Preserve clause, so the entity a counted removal takes from is not in it
    # even when another edit of the same plan is ordinary; unrelated entities are kept.
    plan = build_plan(
        {
            0: REMOVAL,
            2: EditProposal(
                "existing_object",
                WIRE,
                EditOperationKind.ATTRIBUTE,
                "Paint the wire.",
                selection=RegionSelection.ONE,
            ),
        },
        (WRONG, SAT, WRONG),
    )
    text = flux_text(plan)
    assert BIRDS not in preserve_lines(text)
    assert "Remove: one of the birds" in text


def test_the_kept_instances_stay_protected_by_the_count_regions_own_support() -> None:
    # The removal region names how many go, never which: ``count`` selection of ``selection_count``
    # SAM instances. Everything outside the selected masks is protected by the native mask.
    plan = build_plan({0: REMOVAL}, (WRONG, SAT, SAT))
    region = plan.regions[0]
    assert (region.selection, region.selection_count, region.sam_text) == (
        RegionSelection.COUNT,
        1,
        BIRDS,
    )
    assert "Change only inside the supplied native mask; keep all content outside it." in flux_text(
        plan
    )


def _row(
    identifier: str, kind: RequirementKind, depends_on: tuple[str, ...] = ()
) -> tuple[str, RequirementKind, tuple[str, ...]]:
    return (identifier, kind, depends_on)


def test_the_source_rule_reads_the_entity_rows_a_counted_row_depends_on() -> None:
    rows = (
        _row("count", RequirementKind.COUNT, ("birds", "colour")),
        _row("birds", RequirementKind.ENTITY),
        _row("colour", RequirementKind.ATTRIBUTE),
        _row("wire", RequirementKind.ENTITY),
    )
    assert counted_removal_source_ids(rows, {"count"}) == {"birds"}
    assert counted_removal_source_ids(rows, {"birds"}) == {"birds"}
    assert counted_removal_source_ids(rows, {"unknown"}) == frozenset()
    assert counted_removal_source_ids(rows, set()) == frozenset()


@given(
    kinds=st.lists(st.sampled_from(list(RequirementKind)), min_size=1, max_size=8),
    data=st.data(),
)
def test_the_source_rule_only_ever_names_entities_of_the_counted_rows(
    kinds: list[RequirementKind], data: st.DataObject
) -> None:
    ids = [f"r{index}" for index in range(len(kinds))]
    rows = tuple(
        _row(
            identifier,
            kind,
            tuple(data.draw(st.lists(st.sampled_from(ids), max_size=3, unique=True))),
        )
        for identifier, kind in zip(ids, kinds, strict=True)
    )
    counted = set(data.draw(st.lists(st.sampled_from(ids), max_size=len(ids), unique=True)))
    sources = counted_removal_source_ids(rows, counted)
    by_id = {identifier: (kind, deps) for identifier, kind, deps in rows}
    allowed = counted | {dep for identifier in counted for dep in by_id[identifier][1]}
    assert sources <= allowed
    assert all(by_id[identifier][0] is RequirementKind.ENTITY for identifier in sources)
