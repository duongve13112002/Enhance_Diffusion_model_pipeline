"""CPU tests of the decision-295 F2 counted removal: trigger, selection reply and binding.

Every VLM reply here is a labelled scripted double (``ScriptedTransport``); no model runs.
"""

from __future__ import annotations

import base64
import io
import json
import math
from collections.abc import Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.audit_plan import (
    COUNT_REMOVAL_SAME_ENTITY,
    AuditPlan,
    EditOperationKind,
    RegionSelection,
    RequirementStatus,
)
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation, QwenAuditService
from image_correction.count_observation import CountBound, CountDirection
from image_correction.count_removal import (
    COUNT_REMOVAL_SELECT_REVISION,
    CountRemovalError,
    CountRemovalLimits,
    CountRemovalTask,
    bind_selection,
    parse_selection,
    render_selection_prompt,
    selection_schema,
)
from image_correction.language_fields import CountReading as ModelCountReading
from image_correction.masking import combine_masks, validate_mask_png
from image_correction.observation_audit import (
    COUNT_REMOVAL_EDIT_REVISION,
    COUNT_REMOVAL_QUOTE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    EditProposal,
    assemble_audit_plan,
    remove_count_offered,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClient
from image_correction.requirement_ledger import RequirementLedger
from image_correction.sam3_contracts import PixelBox, SamCandidate
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.count_model_context import (  # noqa: F401
    explicit_count_models,
    remember_model_ledger,
    removal_task,
)
from tests.support.field_readings import (
    change_reading,
    count_check_status,
    fielded_ledger,
    observe_count,
    total_reading,
)
from tests.unit.test_edit_batching import examples
from tests.unit.test_missing_object_placement import (
    SAT,
    WRONG,
    approved,
    make_ledger,
    validate_plan,
    verdicts,
)
from tests.unit.test_observation_audit import ScriptedTransport
from tests.unit.test_support_assembly import _mask

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.usefixtures("explicit_count_models")
SIDE = 8
T1_PROMPT = "two cups, the red cup on the table"
T2_PROMPT = "Remove one of the cups, the red cup on the table"
KEEP = ("relation", "the red cup on the table")
COUNT_REGION = "region_count_0"
LIMITS = CountRemovalLimits(
    request_timeout_seconds=30.0,
    max_schema_repairs=1,
    tie_break_policy="refuse_ambiguous",
)
SOURCE = ImageManifestEntry(label="SOURCE", image_id="source-1", sha256="a" * 64, width=8, height=8)


def column_masks(count: int) -> tuple[bytes, ...]:
    # One disjoint one-pixel column per instance on the 8 x 8 synthetic source.
    return tuple(_mask((index, 0, index + 1, SIDE)) for index in range(count))


def sam_candidates(
    masks: Sequence[bytes], query_id: str = COUNT_REGION
) -> tuple[SamCandidate, ...]:
    result = []
    for index, mask in enumerate(masks):
        validated = validate_mask_png(mask, width=SIDE, height=SIDE)
        result.append(
            SamCandidate(
                candidate_id=f"cand-{index + 1:02d}",
                query_id=query_id,
                score=0.9,
                box=PixelBox(**validated.box.model_dump()),
                area_pixels=validated.area_pixels,
                mask_png_base64=base64.b64encode(mask).decode(),
                mask_sha256=validated.sha256,
            )
        )
    return tuple(result)


def t1_ledger(
    prompt: str = T1_PROMPT, count: str = "two cups", *, total: int = 2
) -> RequirementLedger:
    ledger = make_ledger(
        prompt,
        [("count", count), ("entity", "cups"), KEEP],
        max_excerpt_units=8,
        participants={0: (1,)},
    )
    result = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading(
                "total", total, None, "single", False, "cups"
            )
        },
        max_quote_characters=64,
    )
    remember_model_ledger(result)
    return result


def t2_ledger(prompt: str = T2_PROMPT, text: str = "Remove one of the cups") -> RequirementLedger:
    ledger = make_ledger(prompt, [("attribute", text), KEEP], max_excerpt_units=8)
    result = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading(
                "removed", 1, None, "single", False, "cups"
            )
        },
        max_quote_characters=64,
    )
    remember_model_ledger(result)
    return result


def count_plan(
    ledger: RequirementLedger,
    prompt: str,
    *,
    k: int = 1,
    target: str = "cups",
) -> AuditPlan:
    states = (WRONG, *([SAT] * (len(ledger.requirements) - 1)))
    remember_model_ledger(ledger)
    proposal = EditProposal(
        "existing_object",
        target,
        EditOperationKind.REMOVE,
        "Remove the extra cup.",
        k,
        target_quote=target,
    )
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts(*states), proposals={0: proposal}
    )
    return validate_plan(payload, prompt)


def task_for(plan: AuditPlan, instances: int = 3) -> CountRemovalTask:
    return removal_task(
        plan,
        COUNT_REGION,
        sam_candidates(column_masks(instances)),
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )


def refusal(plan: AuditPlan, instances: int = 3) -> str:
    with pytest.raises(CountRemovalError) as caught:
        task_for(plan, instances)
    return caught.value.code


def test_t1_exact_surplus_derives_k_labels_and_a_stable_request_digest() -> None:
    plan = count_plan(t1_ledger(), T1_PROMPT)
    assert plan.schema_version == "0.7"
    task = task_for(plan)
    assert (task.selection_count, task.labels) == (1, ("c1", "c2", "c3"))
    assert task.candidate_ids == ("cand-01", "cand-02", "cand-03")
    assert task.payload["protocol_revision"] == COUNT_REMOVAL_SELECT_REVISION
    assert task.payload["remove_exactly"] == 1
    assert task.payload["candidates"][0]["box_xyxy"] == [0, 0, 125, 1000]
    assert task_for(plan).request_sha256 == task.request_sha256
    # Any change to a bound mask digest changes the request digest.
    shifted = sam_candidates((_mask((0, 0, 2, SIDE)), *column_masks(3)[1:]))
    other = removal_task(
        plan, COUNT_REGION, shifted, width=SIDE, height=SIDE, tie_break_policy="refuse_ambiguous"
    )
    assert other.request_sha256 != task.request_sha256


COUNTED = EditProposal(
    "existing_object",
    "cups",
    EditOperationKind.REMOVE,
    "Remove the extra cup.",
    1,
    target_quote="cups",
)


@pytest.mark.parametrize("target", ["cup", "red cup"])
def test_a_counted_removal_shares_the_plan_with_another_edit(target: str) -> None:
    # Decision 302b (replaces review F-01): the counted removal is one plan edit beside
    # another edit of the same kind of object; the task still derives from its own region.
    ledger = t1_ledger()
    other = EditProposal(
        "existing_object",
        target,
        EditOperationKind.ATTRIBUTE,
        f"Make the {target} blue.",
        selection=RegionSelection.ONE,
    )
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts(WRONG, SAT, WRONG),
        proposals={0: COUNTED, 2: other},
    )
    assert payload["recommendation"] == "edit"
    plan = validate_plan(payload, T1_PROMPT)
    assert plan.schema_version == "0.7"
    assert [item.requirement_ids for item in plan.edits] == [
        (ledger.requirements[0].id,),
        (ledger.requirements[2].id,),
    ]
    assert task_for(plan).selection_count == 1


PAIR_PROMPT = "two cups, two plates, the red cup on the table"
PLATES = EditProposal(
    "existing_object",
    "plates",
    EditOperationKind.REMOVE,
    "Remove the extra plate.",
    1,
    target_quote="plates",
)


def pair_ledger(
    prompt: str = PAIR_PROMPT,
    second: tuple[str, str] = ("count", "two plates"),
) -> RequirementLedger:
    ledger = make_ledger(
        prompt,
        [("count", "two cups"), ("entity", "cups"), second, ("entity", "plates"), KEEP],
        max_excerpt_units=8,
        participants={0: (1,), 2: (3,)},
    )
    return fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading("total", 2, None, "single", False, "cups"),
            ledger.requirements[2].id: ModelCountReading(
                "total", 2, None, "single", False, "plates"
            ),
        },
        max_quote_characters=64,
    )


def pair_plan(
    ledger: RequirementLedger | None = None,
    prompt: str = PAIR_PROMPT,
    second: EditProposal = PLATES,
) -> AuditPlan:
    """Decision 303b: two counted removals of different targets, each its own plan edit."""

    ledger = ledger or pair_ledger()
    remember_model_ledger(ledger)
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts(WRONG, SAT, WRONG, SAT, SAT),
        proposals={0: COUNTED, 2: second},
    )
    return validate_plan(payload, prompt)


def pair_task(plan: AuditPlan, region_id: str, instances: int = 3) -> CountRemovalTask:
    candidates = sam_candidates(column_masks(instances), region_id)
    return removal_task(
        plan, region_id, candidates, width=SIDE, height=SIDE, tie_break_policy="refuse_ambiguous"
    )


def test_two_counted_removals_of_different_targets_are_two_plan_edits() -> None:
    plan = pair_plan()
    ids = [item.id for item in plan.requirements]
    assert plan.schema_version == "0.7"
    assert [(item.id, item.sam_text, item.selection_count) for item in plan.regions] == [
        (COUNT_REGION, "cups", 1),
        ("region_count_2", "plates", 1),
    ]
    assert [(item.id, item.requirement_ids, item.region_ids) for item in plan.edits] == [
        ("edit_requirement_0", (ids[0],), (COUNT_REGION,)),
        ("edit_requirement_2", (ids[2],), ("region_count_2",)),
    ]
    cups, plates = pair_task(plan, COUNT_REGION), pair_task(plan, "region_count_2")
    assert (cups.selection_count, plates.selection_count) == (1, 1)
    # Each removal keeps the other's item and entity; its own target entity is not kept.
    assert cups.payload["keep_requirements"] == ["two plates", "plates", KEEP[1]]
    assert plates.payload["keep_requirements"] == ["two cups", "cups", KEEP[1]]


def test_a_counted_removal_keeps_another_removal_of_any_kind() -> None:
    # Decision 303b: a GLOBAL item is no keep kind, but as another removal it is kept.
    prompt = "two cups, Remove one of the plates, the red cup on the table"
    ledger = make_ledger(
        prompt,
        [
            ("count", "two cups"),
            ("entity", "cups"),
            ("global", "Remove one of the plates"),
            ("entity", "plates"),
            KEEP,
        ],
        participants={0: (1,)},
    )
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading("total", 2, None, "single", False, "cups"),
            ledger.requirements[2].id: ModelCountReading(
                "removed", 1, None, "single", False, "plates"
            ),
        },
        max_quote_characters=64,
    )
    plan = pair_plan(ledger, prompt)
    assert pair_task(plan, COUNT_REGION).payload["keep_requirements"] == [
        "Remove one of the plates",
        "plates",
        KEEP[1],
    ]
    assert pair_task(plan, "region_count_2").payload["keep_requirements"] == [
        "two cups",
        "cups",
        "plates",  # No model declaration excludes this separate preservation obligation.
        KEEP[1],
    ]


def test_a_single_counted_removal_keeps_its_bytes() -> None:
    # No other counted removal: the keep list, so the request digest, is the 0.7 one.
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    assert task.payload["keep_requirements"] == [KEEP[1]]


def _shared_entity_ledger() -> RequirementLedger:
    # Labelled setup: the planner bound both counts to the one cups ENTITY item.
    ledger = make_ledger(
        "two cups, 3 cups, the red cup on the table",
        [("count", "two cups"), ("entity", "two cups"), ("count", "3 cups"), KEEP],
        max_excerpt_units=8,
        participants={0: (1,)},
    )
    items = list(ledger.requirements)
    items[2] = items[2].model_copy(update={"depends_on": items[0].depends_on})
    return ledger.model_copy(update={"requirements": tuple(items)})


@pytest.mark.parametrize(
    "shared_entity,second",
    [
        # One target under another spelling: the folded SAM text is shared.
        (
            False,
            EditProposal(
                "existing_object",
                " \uff23\uff35\uff30\uff33 ",
                EditOperationKind.REMOVE,
                "Remove.",
                1,
            ),
        ),
        # Two counts of one entity under different SAM texts: the ENTITY item is shared.
        (
            True,
            EditProposal("existing_object", "red cups", EditOperationKind.REMOVE, "Remove.", 1),
        ),
    ],
)
def test_two_counted_removals_of_one_target_go_to_review_by_name(
    shared_entity: bool, second: EditProposal
) -> None:
    # Decision 303b (PM choice pending user review): refused by name, never coupled.
    ledger = _shared_entity_ledger() if shared_entity else pair_ledger()
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts(WRONG, SAT, WRONG, *([SAT] * (len(ledger.requirements) - 3))),
        proposals={0: COUNTED, 2: second},
    )
    assert (payload["recommendation"], payload["edits"]) == ("review", [])
    assert payload["open_questions"] == [
        f"Requirement {ledger.requirements[index].id} asks for a counted removal of a "
        f"target another counted removal names ({COUNT_REMOVAL_SAME_ENTITY})."
        for index in (0, 2)
    ]


def test_only_the_removals_of_one_target_are_named() -> None:
    prompt = "two cups, two plates, 3 cups, the red cup on the table"
    ledger = make_ledger(
        prompt,
        [
            ("count", "two cups"),
            ("entity", "two cups"),
            ("count", "two plates"),
            ("entity", "plates"),
            ("count", "3 cups"),
            KEEP,
        ],
        max_excerpt_units=8,
        participants={0: (1,), 2: (3,), 4: (1,)},
    )
    third = EditProposal("existing_object", "cups", EditOperationKind.REMOVE, "Remove.", 1)
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts(WRONG, SAT, WRONG, SAT, WRONG, SAT),
        proposals={0: COUNTED, 2: PLATES, 4: third},
    )
    assert payload["recommendation"] == "review"
    assert [item.split(" asks")[0] for item in payload["open_questions"]] == [
        f"Requirement {ledger.requirements[index].id}" for index in (0, 4)
    ]


@settings(max_examples=examples(100), deadline=None)
@given(
    first=st.lists(st.integers(0, SIDE - 1), min_size=3, max_size=3, unique=True),
    second=st.lists(st.integers(0, SIDE - 1), min_size=3, max_size=3, unique=True),
    data=st.data(),
)
def test_overlapping_removals_each_bind_their_own_selection(
    first: list[int], second: list[int], data: Any
) -> None:
    # Decision 306b: three instances each ("two cups", "two plates"). A removal whose union
    # meets an instance another removal keeps is no refusal; each binds its own k-set alone,
    # and only its own kept instances refuse it (pre-mortem 2.4). The count and keep checks
    # of the verification decide the run.
    plan = pair_plan()
    for region_id, columns in ((COUNT_REGION, first), ("region_count_2", second)):
        chosen = data.draw(st.sampled_from(columns))
        masks = tuple(_mask((column, 0, column + 1, SIDE)) for column in columns)
        candidates = sam_candidates(masks, region_id)
        task = removal_task(
            plan,
            region_id,
            candidates,
            width=SIDE,
            height=SIDE,
            tie_break_policy="refuse_ambiguous",
        )
        selected = (candidates[columns.index(chosen)].candidate_id,)
        binding = bind_selection(
            task, selected, candidates, width=SIDE, height=SIDE, selection_evidence_sha256="e" * 64
        )
        assert binding.selected_candidate_ids == selected


def test_t1_digit_total_and_a_larger_surplus_are_typed() -> None:
    prompt = "3 cups, the red cup on the table"
    plan = count_plan(t1_ledger(prompt, "3 cups", total=3), prompt, k=2)
    assert task_for(plan, 5).selection_count == 2


@pytest.mark.parametrize(
    "kind,text",
    [
        ("entity", "red cup"),
        ("count", "one red cup"),
        ("attribute", "red cup"),
        ("relation", "the red cup on the table"),
        ("identity", "my own cup"),
        ("event", "a cup falling"),
    ],
)
def test_every_other_mandatory_requirement_is_kept(kind: str, text: str) -> None:
    # Review F1: an instance another mandatory requirement needs (entity, count,
    # attribute, relation, identity, event) is a keep requirement; the counted item and
    # the ENTITY item that names the removal target ("cups") are not.
    prompt = f"two cups, {text}"
    ledger = make_ledger(
        prompt,
        [("count", "two cups"), ("entity", "cups"), (kind, text)],
        max_excerpt_units=8,
        participants={0: (1,)},
    )
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading("total", 2, None, "single", False, "cups"),
        },
        max_quote_characters=64,
    )
    assert task_for(count_plan(ledger, prompt)).payload["keep_requirements"] == [text]


def test_only_model_bound_target_entities_are_removed_from_keep_obligations() -> None:
    # A spelling match cannot remove the unbound CUPS obligation from preservation.
    prompt = "Remove one of the cups, CUPS, the red cup on the table"
    ledger = make_ledger(
        prompt,
        [("attribute", "Remove one of the cups"), ("entity", "the cups"), ("entity", "CUPS"), KEEP],
        max_excerpt_units=8,
        participants={0: (1,)},
    )
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading(
                "removed", 1, None, "single", False, "cups"
            ),
        },
        max_quote_characters=64,
    )
    plan = count_plan(ledger, prompt)
    removal = plan.requirements[0]
    assert [plan.requirements[1].id] == list(removal.depends_on)
    assert task_for(plan).payload["keep_requirements"] == ["CUPS", "the red cup on the table"]


def test_selection_prompt_lists_keep_requirements() -> None:
    # Pre-mortem 2.1 / risk 2: every other mandatory requirement is a keep requirement
    # of the selection call.
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    assert task.payload["keep_requirements"] == ["the red cup on the table"]
    prompt, schema = render_selection_prompt(task, SOURCE)
    assert prompt.stage == "audit_plan" and prompt.images == (SOURCE,)
    assert "Never remove an object that a keep requirement" in prompt.system_text
    user = json.loads(prompt.user_text)
    assert user["keep_requirements"] == ["the red cup on the table"]
    assert user["output_schema"] == schema == selection_schema(task)
    assert schema["properties"]["remove"]["maxItems"] == 1
    assert schema["properties"]["remove"]["items"]["enum"] == ["c1", "c2", "c3"]


def test_trigger_reads_ledger_text_only() -> None:
    # Pre-mortem 2.6 / risk 6: the task carries only trusted ledger texts and SAM geometry;
    # the plan has no enhanced prompt, and the same plan gives the same digest.
    plan = count_plan(t1_ledger(), T1_PROMPT)
    task = task_for(plan)
    texts = {item.text for item in plan.requirements}
    assert task.payload["requirement"] in texts
    assert set(task.payload["keep_requirements"]) <= texts
    assert all(item.source.ref == "original_prompt" for item in plan.requirements)
    assert set(task.payload) == {
        "protocol_revision",
        "requirement",
        "target",
        "remove_exactly",
        "candidates",
        "keep_requirements",
    }


@pytest.mark.parametrize(
    "prompt,count,k,target,instances,code",
    [
        (T1_PROMPT, "two cups", 2, "cups", 3, "count_removal_count_mismatch"),
        (T1_PROMPT, "two cups", 1, "cups", 2, "count_removal_not_surplus"),
        (T1_PROMPT, "two cups", 1, "cups", 1, "count_removal_not_surplus"),
        (T1_PROMPT, "two cups", 1, "cups", 0, "count_removal_not_surplus"),
        (T1_PROMPT, "two cups", 1, "mugs", 3, "count_removal_count_mismatch"),
    ],
)
def test_trigger_refuses_unquantified_negative_lenient(
    prompt: str, count: str, k: int, target: str, instances: int, code: str
) -> None:
    # Pre-mortem 2.7: only an exact, application-read surplus of exactly k triggers.
    plan = count_plan(t1_ledger(prompt, count), prompt, k=k, target=target)
    assert refusal(plan, instances) == code


def test_t1_without_a_bound_entity_is_untyped() -> None:
    # I3: a COUNT item the ledger binds to no entity has no attested total.
    prompt = "two cups, the red cup on the table"
    ledger = make_ledger(prompt, [("count", "two cups"), KEEP], max_excerpt_units=8)
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading("total", 2, None, "single", False, "cups"),
        },
        max_quote_characters=64,
    )
    assert refusal(count_plan(ledger, prompt)) == "count_removal_count_untyped"


def test_t2_edit_form_removes_the_named_number_of_a_larger_set() -> None:
    plan = count_plan(t2_ledger(), T2_PROMPT)
    assert task_for(plan).selection_count == 1
    # k == M is every instance: the ALL selection and G29, never a counted removal.
    assert refusal(plan, 1) == "count_removal_not_surplus"
    assert refusal(count_plan(t2_ledger(), T2_PROMPT, k=2)) == "count_removal_count_mismatch"


@pytest.mark.parametrize(
    "text,noun",
    [
        ("delete 1 cups", "cups"),
        ("Take away one of cups", "cups"),
        ("get rid of one of the cups", "cups"),
        ("ERASE 1 OF THE CUPS.", "CUPS"),
    ],
)
def test_t2_takes_its_k_from_a_removed_reading_whatever_the_wording(text: str, noun: str) -> None:
    # Decisions 576, 577: no wording is matched; the planner's ``removed`` reading is the k.
    prompt = f"{text}, the red cup on the table"
    ledger = make_ledger(prompt, [("attribute", text), KEEP])
    proposal = EditProposal(
        "existing_object", "cups", EditOperationKind.REMOVE, "Remove.", 1, target_quote=noun
    )
    plan = validate_plan(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts(WRONG, SAT), proposals={0: proposal}),
        prompt,
    )
    readings = {
        plan.requirements[0].id: ModelCountReading("removed", 1, None, "single", False, noun)
    }
    task = removal_task(
        plan,
        COUNT_REGION,
        sam_candidates(column_masks(3)),
        width=SIDE,
        height=SIDE,
        readings=readings,
        tie_break_policy="refuse_ambiguous",
    )
    assert task.selection_count == 1


@pytest.mark.parametrize(
    "reading",
    [
        pytest.param(None, id="no_reading"),
        pytest.param(total_reading(1), id="a_total_not_a_removal"),
        pytest.param(change_reading(1), id="an_addition"),
        pytest.param(change_reading(-2), id="another_amount_than_the_plan_k"),
    ],
)
def test_t2_refuses_a_reading_that_does_not_state_its_removal(reading: Any) -> None:
    # Wrong-authorization class: only a removed reading of exactly the plan's k may authorize.
    plan = count_plan(t2_ledger(), T2_PROMPT)
    readings = {} if reading is None else {plan.requirements[0].id: reading}
    with pytest.raises(CountRemovalError) as caught:
        removal_task(
            plan,
            COUNT_REGION,
            sam_candidates(column_masks(3)),
            width=SIDE,
            height=SIDE,
            readings=readings,
            tie_break_policy="refuse_ambiguous",
        )
    assert caught.value.code in {"count_removal_count_untyped", "count_removal_count_mismatch"}


def test_task_refuses_invalid_plan_state_and_inputs() -> None:
    plan = count_plan(t1_ledger(), T1_PROMPT)
    candidates = sam_candidates(column_masks(3))
    satisfied = plan.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"status": RequirementStatus.SATISFIED})
                for item in plan.requirements
            )
        }
    )
    cases: list[tuple[Any, ...]] = [
        (satisfied, COUNT_REGION, candidates, SIDE, SIDE),
        (plan, "region_missing", candidates, SIDE, SIDE),
        (plan, COUNT_REGION, (*candidates, candidates[0]), SIDE, SIDE),
        (plan, COUNT_REGION, candidates, 0, SIDE),
        (plan, COUNT_REGION, candidates, SIDE, True),
        (plan, COUNT_REGION, ("not-a-candidate",), SIDE, SIDE),
        (plan.model_dump(mode="json"), COUNT_REGION, candidates, SIDE, SIDE),
    ]
    for item, region_id, given_candidates, width, height in cases:
        with pytest.raises(CountRemovalError) as caught:
            removal_task(
                item,
                region_id,
                given_candidates,
                width=width,
                height=height,
                tie_break_policy="refuse_ambiguous",
            )
        assert caught.value.code == "count_removal_plan_invalid"


def test_remove_count_is_offered_only_for_a_readable_non_negative_number() -> None:
    ledger = make_ledger(
        "two cups, no spoons, some plates",
        [("count", "two cups"), ("negative", "no spoons"), ("count", "some plates")],
        negation_quotes={1: "no spoons"},
    )
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: ModelCountReading("total", 2, None, "single", False, "cups"),
        },
        max_quote_characters=64,
    )
    assert remove_count_offered(ledger, 0, count_removal=True)
    assert not remove_count_offered(ledger, 0, count_removal=False)
    assert not remove_count_offered(ledger, 1, count_removal=True)
    assert not remove_count_offered(ledger, 2, count_removal=True)


def reply(visible: object = 3, remove: object = ("c2",)) -> dict[str, Any]:
    return {
        "visible_count": visible,
        "remove": list(remove) if isinstance(remove, tuple) else remove,
    }


def test_parse_selection_returns_sorted_candidate_ids() -> None:
    prompt = "2 cups, the red cup on the table"
    task = task_for(count_plan(t1_ledger(prompt, "2 cups"), prompt, k=2), 4)
    outcome = parse_selection(task, reply(4, ("c4", "c1")))
    assert outcome.selected_candidate_ids == ("cand-01", "cand-04") and outcome.refusal is None


def test_selection_unknown_refuses() -> None:
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    assert parse_selection(task, reply("unknown")).refusal == "count_removal_visible_unknown"


def test_visible_count_mismatch_refuses() -> None:
    # Pre-mortem 2.3 / 2.4 / risk 7: a merged, missed or extra SAM instance.
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    for visible in (0, 2, 4):
        assert parse_selection(task, reply(visible)).refusal == "count_removal_visible_mismatch"


@pytest.mark.parametrize(
    "remove,code",
    [
        ((), "count_removal_selection_ambiguous"),
        (("c1", "c1"), "count_removal_selection_invalid"),
        (("c4",), "count_removal_selection_invalid"),
        (("C1",), "count_removal_selection_invalid"),
        (("cand-01",), "count_removal_selection_invalid"),
    ],
)
def test_selection_wrong_count_or_label_refuses(remove: tuple[str, ...], code: str) -> None:
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    outcome = parse_selection(task, reply(3, remove))
    assert (outcome.selected_candidate_ids, outcome.refusal) == (None, code)


@pytest.mark.parametrize(
    "payload",
    [
        {"visible_count": 3},
        {"remove": ["c1"]},
        {"visible_count": 3, "remove": ["c1"], "reason": "x"},
        {"visible_count": True, "remove": ["c1"]},
        {"visible_count": 3.0, "remove": ["c1"]},
        {"visible_count": "3", "remove": ["c1"]},
        {"visible_count": "none", "remove": ["c1"]},
        {"visible_count": 3, "remove": "c1"},
        {"visible_count": 3, "remove": [1]},
        {"visible_count": 3, "remove": ["c1"] * 129},
    ],
)
def test_parse_rejects_malformed(payload: dict[str, Any]) -> None:
    # Risk 10: structural faults raise (repairable once by the client), never pass.
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    with pytest.raises(ValidationError):
        parse_selection(task, payload)


@given(
    payload=st.recursive(
        st.none() | st.booleans() | st.integers(-5, 1005) | st.text(max_size=6),
        lambda children: (
            st.lists(children, max_size=4)
            | st.dictionaries(
                st.sampled_from(["visible_count", "remove", "x"]), children, max_size=3
            )
        ),
        max_leaves=8,
    )
)
def test_parse_never_accepts_anything_but_k_labels_property(payload: object) -> None:
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    try:
        outcome = parse_selection(task, payload)  # type: ignore[arg-type]
    except (ValidationError, AttributeError, TypeError):
        return
    if outcome.selected_candidate_ids is not None:
        assert isinstance(payload, dict) and payload["visible_count"] == 3
        assert len(outcome.selected_candidate_ids) == 1
        assert set(outcome.selected_candidate_ids) <= set(task.candidate_ids)


def bind(task: CountRemovalTask, ids: tuple[str, ...], candidates: Sequence[SamCandidate]) -> Any:
    return bind_selection(
        task, ids, candidates, width=SIDE, height=SIDE, selection_evidence_sha256="e" * 64
    )


def test_binding_names_the_selected_masks_and_their_union() -> None:
    masks = column_masks(3)
    candidates = sam_candidates(masks)
    task = removal_task(
        count_plan(t1_ledger(), T1_PROMPT),
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )
    binding = bind(task, ("cand-02",), candidates)
    assert binding.selected_mask_sha256s == (candidates[1].mask_sha256,)
    assert binding.union_mask_sha256 == combine_masks((masks[1],), width=SIDE, height=SIDE).sha256
    assert (binding.request_sha256, binding.requirement_id) == (
        task.request_sha256,
        task.requirement_id,
    )
    assert binding.selection_evidence_sha256 == "e" * 64


def test_binding_refuses_a_changed_set_selection_or_mask() -> None:
    candidates = sam_candidates(column_masks(3))
    task = removal_task(
        count_plan(t1_ledger(), T1_PROMPT),
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )
    corrupt = candidates[0].model_copy(update={"mask_png_base64": "not base64!"})
    forged = candidates[0].model_copy(update={"mask_sha256": "f" * 64})
    cases = [
        (("cand-01",), tuple(reversed(candidates)), "count_removal_candidate_set_mismatch"),
        (("cand-01",), candidates[:2], "count_removal_candidate_set_mismatch"),
        ((), candidates, "count_removal_selection_invalid"),
        (("cand-01", "cand-02"), candidates, "count_removal_selection_invalid"),
        (("cand-09",), candidates, "count_removal_selection_invalid"),
        (("cand-01",), (corrupt, *candidates[1:]), "count_removal_mask_invalid"),
        (("cand-02",), (forged, *candidates[1:]), "count_removal_mask_invalid"),
    ]
    for ids, given_candidates, code in cases:
        with pytest.raises(CountRemovalError) as caught:
            bind(task, ids, given_candidates)
        assert caught.value.code == code


def test_binding_refuses_an_unsorted_selection() -> None:
    prompt = "2 cups, the red cup on the table"
    candidates = sam_candidates(column_masks(4))
    task = removal_task(
        count_plan(t1_ledger(prompt, "2 cups"), prompt, k=2),
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )
    with pytest.raises(CountRemovalError, match="count_removal_selection_invalid"):
        bind(task, ("cand-03", "cand-01"), candidates)
    with pytest.raises(CountRemovalError, match="count_removal_selection_invalid"):
        bind(task, ("cand-01", "cand-01"), candidates)


def test_overlap_with_kept_instance_binds_and_a_lost_kept_instance_fails() -> None:
    # Decision 307: a union touching a kept instance of the same removal is bound, so the
    # editor runs; only the selected mask is the union, and the final count decides.
    masks = (_mask((0, 0, 3, SIDE)), _mask((2, 0, 5, SIDE)), _mask((6, 0, 8, SIDE)))
    candidates = sam_candidates(masks)
    task = removal_task(
        count_plan(t1_ledger(), T1_PROMPT),
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )
    binding = bind(task, ("cand-01",), candidates)
    assert binding.selected_candidate_ids == ("cand-01",)
    assert binding.union_mask_sha256 == combine_masks((masks[0],), width=SIDE, height=SIDE).sha256
    # The touched kept instance lost in the edit leaves 1 of the 2 cups: never a match.
    reading = ModelCountReading("total", 2, None, "single", False, "cups")
    lost = observe_count("two cups", CountBound.EXACT, 2, 1, ("cups",), reading=reading)
    assert lost.typed and lost.direction is CountDirection.DEFICIT
    satisfied = RequirementStatus.SATISFIED
    assert (
        count_check_status(satisfied, "two cups", lost, ("cups",), reading=reading) is not satisfied
    )
    kept = observe_count("two cups", CountBound.EXACT, 2, 2, ("cups",), reading=reading)
    assert count_check_status(satisfied, "two cups", kept, ("cups",), reading=reading) is satisfied


def _pixels(png: bytes) -> set[tuple[int, int]]:
    image = Image.open(io.BytesIO(png)).convert("L")
    return {(x, y) for y in range(SIDE) for x in range(SIDE) if image.getpixel((x, y))}


@given(
    total=st.integers(1, 4),
    surplus=st.integers(1, 3),
    picked=st.lists(st.integers(1, 7), unique=True, max_size=7),
)
def test_approval_is_exactly_k_and_edits_nothing_outside_property(
    total: int, surplus: int, picked: list[int]
) -> None:
    # Hypothesis (decision 130): a selection passes only with exactly k distinct labels of
    # the SAM set, and the bound union covers the selected masks and no kept pixel.
    instances = total + surplus
    prompt = f"{total} cups, the red cup on the table"
    masks = column_masks(instances)
    candidates = sam_candidates(masks)
    task = removal_task(
        count_plan(t1_ledger(prompt, f"{total} cups", total=total), prompt, k=surplus),
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )
    labels = [f"c{item}" for item in picked]
    outcome = parse_selection(task, {"visible_count": instances, "remove": labels})
    valid = len(labels) == surplus and all(item <= instances for item in picked)
    assert (outcome.selected_candidate_ids is not None) is valid
    if outcome.selected_candidate_ids is None:
        return
    binding = bind(task, outcome.selected_candidate_ids, candidates)
    chosen = {task.candidate_ids.index(item) for item in binding.selected_candidate_ids}
    assert len(chosen) == surplus and chosen == {item - 1 for item in picked}
    union = combine_masks(tuple(masks[i] for i in sorted(chosen)), width=SIDE, height=SIDE)
    assert union.sha256 == binding.union_mask_sha256
    kept = set().union(*(_pixels(masks[i]) for i in range(instances) if i not in chosen))
    assert not _pixels(union.png) & kept


@pytest.mark.parametrize(
    "timeout,repairs",
    [
        *[(0.0, 1), (-1.0, 1), (math.nan, 1), (math.inf, 1), (True, 1), ("1", 1)],
        *[(30.0, 2), (30.0, -1), (30.0, True), (30.0, 1.0)],
    ],
)
def test_limits_refuse_values_outside_their_bounds(timeout: Any, repairs: Any) -> None:
    with pytest.raises(ValueError):
        CountRemovalLimits(
            request_timeout_seconds=timeout,
            max_schema_repairs=repairs,
            tie_break_policy="refuse_ambiguous",
        )
    with pytest.raises(ValueError):
        CountRemovalLimits(
            request_timeout_seconds=30.0,
            max_schema_repairs=1,
            tie_break_policy="pick_any",  # type: ignore[arg-type]
        )


def test_limits_accept_the_bounds() -> None:
    assert CountRemovalLimits(600.0, 0, "refuse_ambiguous").max_schema_repairs == 0
    assert CountRemovalLimits(0.5, 1, "select_eligible").request_timeout_seconds == 0.5


@pytest.mark.parametrize("timeout", [600.5, 1e9, 1e18])
def test_limits_have_no_source_ceiling_on_the_request_timeout(timeout: float) -> None:
    assert CountRemovalLimits(timeout, 1, "refuse_ambiguous").request_timeout_seconds == timeout


def _service(root: Path, transport: ScriptedTransport, limits: CountRemovalLimits | None) -> Any:
    @contextmanager
    def client_context() -> Any:
        with QwenClient(
            project_root=root,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1", expected_model="qwen35-2b"
            ),
            transport=transport,
        ) as client:
            yield client

    return QwenAuditService(
        paths=ProjectPaths(root),
        renderer=VlmPromptRenderer(ROOT),
        client_context=client_context,
        protocol="observation_first_v1",
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        count_removal=limits,
    )


def _invocation(root: Path, name: str, extra_calls: int = 1) -> AuditInvocation:
    request, source = request_and_source(root, name)
    request = request.model_copy(
        update={
            "original_prompt": T1_PROMPT,
            "policy": approved(max_extra_vlm_calls=extra_calls),
        }
    )
    return AuditInvocation(
        request=request,
        source_image=source,
        change_kind_ceiling=UNGATED_CHANGE_KINDS,
        # Test-only: a ledger minted with the planner's checked count of "two cups".
        trusted_requirement_ledger=t1_ledger(),
    )


def _audit_calls(remove_count: object = 1) -> list[str]:
    observed = {
        "r0": {
            "requirement": "two cups",
            "evidence": "Three cups.",
            "answer": "no - shown but different",
        },
        "r1": {"requirement": "cups", "evidence": "Cups.", "answer": "yes - clearly shown"},
        "r2": {
            "requirement": "the red cup on the table",
            "evidence": "A red cup on the table.",
            "answer": "yes - clearly shown",
        },
    }
    proposed = {
        "r0": {
            "requirement": "two cups",
            "instruction": "Remove one of the cups.",
            "action": "existing_object:remove",
            "target": "cups",
            "selection": "all",
            "remove_count": remove_count,
            # A fielded ledger asks the target's source words with the number (G2h).
            "target_quote": "cups",
        }
    }
    return [json.dumps(observed), json.dumps(proposed)]


def test_service_audit_offers_remove_count_and_assembles_a_count_plan(project_tmp: Path) -> None:
    transport = ScriptedTransport(_audit_calls())
    execution = _service(project_tmp, transport, LIMITS).audit(_invocation(project_tmp, "f2-audit"))
    assert len(transport.calls) == 2  # no placement call rides with a counted removal
    edit_call = json.dumps(transport.calls[1]["messages"])
    # A fielded ledger asks the number with the target's quote: the quote revision.
    assert COUNT_REMOVAL_QUOTE_REVISION in edit_call and "remove_count" in edit_call
    region = next(item for item in execution.plan.regions if item.id == COUNT_REGION)
    assert (region.selection.value, region.selection_count) == ("count", 1)
    assert execution.plan.schema_version == "0.7"


def test_service_audit_without_f2_keeps_the_v01_edit_call(project_tmp: Path) -> None:
    calls = _audit_calls()
    proposed = json.loads(calls[1])
    del proposed["r0"]["remove_count"], proposed["r0"]["target_quote"]
    transport = ScriptedTransport([calls[0], json.dumps(proposed)])
    execution = _service(project_tmp, transport, None).audit(_invocation(project_tmp, "f2-off"))
    edit_call = json.dumps(transport.calls[1]["messages"])
    assert OBSERVATION_AUDIT_REVISION in edit_call and COUNT_REMOVAL_EDIT_REVISION not in edit_call
    assert "remove_count" not in json.dumps(transport.calls[1]["response_schema"])
    assert all(
        item.selection is None or item.selection.value != "count" for item in execution.plan.regions
    )


def test_service_selection_spends_one_bounded_call_and_keeps_the_reply(project_tmp: Path) -> None:
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    transport = ScriptedTransport([json.dumps(reply(3, ("c3",)))])
    outcome, evidence = _service(project_tmp, transport, LIMITS).select_count_removal(
        _invocation(project_tmp, "f2-select"), task, deadline_seconds=40.0
    )
    assert outcome.selected_candidate_ids == ("cand-03",) and evidence is not None
    # The timeout is the configured cap, lowered by the deadline over the repair budget.
    assert transport.calls[0]["timeout_seconds"] == 20.0
    stored = list((project_tmp / "runs" / "f2-select" / "vlm").glob("count-removal-*/*"))
    assert stored, "the raw selection reply is kept as audit evidence"


@pytest.mark.parametrize("damage", ["record_sha", "file_bytes", "file_missing", "no_record"])
def test_selection_evidence_must_resolve_to_the_hashed_reply(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    # Review F7: the evidence digest is minted only from a persisted reply that re-hashes.
    import dataclasses

    original = QwenAuditService._persist_raw_responses_redacted

    def persist(self: QwenAuditService, *args: object, **kwargs: object) -> object:
        records = original(self, *args, **kwargs)  # type: ignore[arg-type]
        path = project_tmp / records[-1].relative_path
        if damage == "record_sha":
            return [*records[:-1], dataclasses.replace(records[-1], sha256="0" * 64)]
        if damage == "file_bytes":
            path.write_bytes(path.read_bytes() + b" ")
        elif damage == "file_missing":
            path.unlink()
        else:
            return []
        return records

    monkeypatch.setattr(QwenAuditService, "_persist_raw_responses_redacted", persist)
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    transport = ScriptedTransport([json.dumps(reply(3, ("c3",)))])
    outcome, evidence = _service(project_tmp, transport, LIMITS).select_count_removal(
        _invocation(project_tmp, f"f7-{damage}"), task, deadline_seconds=40.0
    )
    assert (outcome.refusal, outcome.selected_candidate_ids, evidence) == (
        "count_removal_selection_failed",
        None,
        None,
    )


def test_selection_deadline_refuses(project_tmp: Path) -> None:
    # Pre-mortem 5.2: no call is spent once the job deadline has passed.
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    transport = ScriptedTransport([])
    outcome, evidence = _service(project_tmp, transport, LIMITS).select_count_removal(
        _invocation(project_tmp, "f2-deadline"), task, deadline_seconds=0.0
    )
    assert (outcome.refusal, evidence, transport.calls) == (
        "count_removal_deadline_exceeded",
        None,
        [],
    )


def test_selection_broken_reply_without_repair_budget_refuses(project_tmp: Path) -> None:
    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    transport = ScriptedTransport([json.dumps({"visible_count": 3})])
    outcome, evidence = _service(project_tmp, transport, LIMITS).select_count_removal(
        _invocation(project_tmp, "f2-broken", extra_calls=0), task, deadline_seconds=40.0
    )
    assert (outcome.refusal, evidence) == ("count_removal_reply_invalid", None)
    assert len(transport.calls) == 1


def test_selection_requires_configured_limits(project_tmp: Path) -> None:
    from image_correction.audit_service import AuditExecutionError

    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    with pytest.raises(AuditExecutionError) as caught:
        _service(project_tmp, ScriptedTransport([]), None).select_count_removal(
            _invocation(project_tmp, "f2-none"), task, deadline_seconds=40.0
        )
    assert caught.value.code == "count-removal-unsupported"
    with pytest.raises(ValueError, match="observation-first"):
        QwenAuditService(
            paths=ProjectPaths(project_tmp),
            renderer=VlmPromptRenderer(ROOT),
            client_context=lambda: None,  # type: ignore[arg-type,return-value]
            protocol="full_audit_plan_v06",
            count_removal=LIMITS,
        )
