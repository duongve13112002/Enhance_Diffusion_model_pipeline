"""C2: placement of an object that a requirement adds (user decisions 123 and 124b).

Every Qwen reply here is scripted by ``ScriptedTransport``, a labeled test double, and
every SAM answer by the labeled ``SamExecutor`` double from the support-assembly tests.
No model, SAM worker or editor runs; nothing here is live evidence.

The tests of the removed English placement and count grammar left with it (decisions 576, 591);
the count comes from the reply's reading, the relation and anchor from the planner's checked
fields. The ``placement_planning`` profile tests are in ``test_placement_profiles``.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import fields as dataclass_fields
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from pydantic import ValidationError

import image_correction.support_assembly as assembly_module
from image_correction.add_counts import CountForm, CountReading
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    Recommendation,
    RegionKind,
    RegionSelection,
    RequirementStatus,
)
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
)
from image_correction.config import (
    SupportPreviewSettings,
    load_runtime_settings,
    placement_host_contact_fraction,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_gate import PreEditorStatus
from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MaskTransport, RegionSupportKind
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.masking import validate_mask_png
from image_correction.observation_audit import (
    MAX_ADDED_INSTANCES,
    MAX_SCENE_OBJECTS,
    PLACEMENT_REVISION,
    EditProposal,
    ObservationVerdict,
    PlacementAnchor,
    PlacementCode,
    PlacementDecision,
    PlacementGroup,
    PlacementLimits,
    PlacementOutcome,
    _relation_holds,
    assemble_audit_plan,
    finalize_placements,
    location_phrase,
    parse_placement_reply,
    placement_groups,
    placement_schema,
    render_placement_prompt,
    validate_placement,
)
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedPlacement,
)
from image_correction.prompts import (
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.qwen_client import QwenClient
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    reconcile_audit_plan,
)
from image_correction.support_assembly import (
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.support_preview import (
    FrozenSupportPreview,
    PluralCandidateApproval,
    create_support_preview,
)
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.generation_polarity import carry, with_fields
from tests.support.model_ledger_fixtures import declare_standalone_exclusions
from tests.unit import test_correction_gate as gate_tests
from tests.unit.test_observation_audit import ScriptedTransport
from tests.unit.test_support_assembly import (
    CONFIG_SHA,
    SOURCE,
    SOURCE_SHA,
    SamExecutor,
    _capabilities,
    _mask,
    _sam_provenance,
)

ROOT = Path(__file__).resolve().parents[2]
CAT_PROMPT = "a bench in a park, a cat, no dog"
CUP_PROMPT = "a intact table, a cup on the table"
COUNT_PROMPT = "a intact table, 2 cups on the table"

LIMITS = PlacementLimits(
    max_placements_per_audit=1,
    min_box_area_fraction=0.002,
    max_box_area_fraction=0.25,
    max_occlusion_fraction=0.3,
    min_host_contact_fraction=0.2,
    host_match_min_iou=0.9,
    max_adjacency_gap_fraction=0.05,
    max_instance_scale_ratio=3.0,
    max_schema_repairs=1,
    request_timeout_seconds=30.0,
    max_placement_context_bytes=4096,
)

SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)
MISSING = (RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
HIDDEN = (RequirementStatus.UNVERIFIABLE, ObservationType.OCCLUDED)


# Historical width arguments have no authority in this fixture. Atomicity is an explicitly
# authored model declaration below; production has no width-derived atomicity setting.
def make_ledger(
    prompt: str,
    items: list[tuple[str, str]],
    *,
    max_excerpt_units: int = 4,
    stated: bool = False,
    relations: dict[int, tuple[str, int]] | None = None,
    negation_quotes: dict[int, str] | None = None,
    participants: dict[int, tuple[int, ...]] | None = None,
) -> RequirementLedger:
    """A planner-double ledger; ``stated`` makes it a v3 reply whose checked items say each text
    is a plain noun phrase (the model's statement that earns automatic reference authority).

    ``relations`` maps the index of a RELATION item to the labelled double's reading of it
    (G7b): the closed ``relation_type`` and the index of its anchor ENTITY item. It makes the
    reply a stated v3 one; the item lists every ENTITY item in ``depends_on``."""

    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    entries = [
        {
            "segment": next(
                segment.index for segment in planner_segments(original) if excerpt in segment.text
            ),
            "kind": kind,
            "atomic": True,
            "depends_on": []
            if kind in {"count", "attribute", "relation", "negative", "identity", "event"}
            else None,
            "excerpt": excerpt,
        }
        for kind, excerpt in items
    ]
    if relations:
        stated = True
        entities = [i for i, (kind, _) in enumerate(items) if kind == "entity"]
        for index, (relation, anchor) in relations.items():
            entries[index].update(
                depends_on=entities, relation_type=relation, relation_anchor=anchor
            )
    if participants is not None:
        for index, targets in participants.items():
            entries[index]["depends_on"] = list(targets)
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": with_fields(entries, negation_quotes=negation_quotes),
        }
        if stated
        else {
            "contract_version": "3",
            "coverage_complete": True,
            "stage": "requirement_planning",
            "requirements": entries,
        }
    )
    ledger = _ledger_of(payload, original, max_excerpt_units)
    if not stated:
        return ledger
    carried = carry(ledger, payload, original)
    record = carried.language_fields
    assert record is not None
    plain = tuple(item.model_copy(update={"plain_noun_phrase": True}) for item in record.items)
    return carried.model_copy(
        update={"language_fields": record.model_copy(update={"items": plain})}
    )


def _ledger_of(
    payload: RequirementPlannerPayload, original: PromptEnvelope, max_excerpt_units: int
) -> RequirementLedger:
    return ledger_from_planner_payload(
        edit_instruction=False,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        order_verdicts=None,
    )


def cat_ledger(*, stated: bool = False) -> RequirementLedger:
    ledger = make_ledger(
        CAT_PROMPT,
        [
            ("entity", "a bench"),
            ("global", "in a park"),
            ("entity", "a cat"),
            ("negative", "no dog"),
        ],
        stated=stated,
        negation_quotes={3: "no dog"},
    )
    return declare_standalone_exclusions(ledger)


def count_ledger(prompt: str = COUNT_PROMPT, count: str = "2 cups") -> RequirementLedger:
    return make_ledger(
        prompt,
        [("entity", "a intact table"), ("count", count), ("relation", "cups on the table")],
        relations={2: ("on", 0)},
    )


def verdicts(*pairs: tuple[RequirementStatus, ObservationType]) -> tuple[ObservationVerdict, ...]:
    return tuple(ObservationVerdict(status, observation, "Seen.") for status, observation in pairs)


def approved(**changes: Any) -> CorrectionPolicy:
    values: dict[str, Any] = {
        "allow_global_edit": True,
        "placement_approval": "approved_scope",
        "preservation_mode": "semantic",
        "max_extra_vlm_calls": None if changes.get("extra_vlm_calls_unlimited") else 1,
    }
    return CorrectionPolicy.model_validate({**values, **changes})


def add(target: str, instruction: str = "Add the missing object.") -> EditProposal:
    return EditProposal("add_missing_object", target, None, instruction)


def validate_plan(
    plan: dict[str, Any], prompt: str, policy: CorrectionPolicy | None = None
) -> AuditPlan:
    return AuditPlan.validate_payload(
        plan,
        context=AuditPlanValidationContext(original_prompt=prompt, policy=policy or approved()),
    )


def cat_case() -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    ledger = cat_ledger()
    assert [item.text for item in ledger.requirements] == [
        "a bench",
        "in a park",
        "a cat",
        "no dog",
    ]
    return ledger, verdicts(SAT, SAT, MISSING, ABSENT), {2: add("cat")}


BENCH = [100, 500, 400, 700]
READ_ONE = CountReading(CountForm.UNQUANTIFIED, 1, "a")


def cat_reply(**changes: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "object": "cat",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "a cat",
        "existing_boxes": [],
        "visible_count": 0,
        "keep": {"k0": {"item": "a bench", "boxes": [BENCH]}},
        "scene_objects": [],
        "forbidden_conflict": "none",
        "new_boxes": [[600, 550, 800, 800]],
        "status": "proposed",
    }
    reply.update(changes)
    return reply


def count_case(
    ledger: RequirementLedger | None = None,
) -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    ledger = ledger or count_ledger()
    assert [item.text for item in ledger.requirements][2] == "cups on the table"
    proposals = {1: add("cup", "Add a second cup."), 2: add("cup", "Put the cup on the table.")}
    return ledger, verdicts(SAT, WRONG, WRONG), proposals


TABLE = [0, 450, 1000, 1000]
SMALL_HOST = [500, 500, 590, 590]
EXISTING_CUP = [200, 500, 300, 600]


def table_anchor(**changes: Any) -> dict[str, Any]:
    anchor: dict[str, Any] = {
        "name": "a intact table",
        "relation": "on",
        "keep_item": "k0",
        "box": TABLE,
    }
    anchor.update(changes)
    return anchor


def count_reply(**changes: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "object": "cup",
        "count_form": "total",
        "count_value": 2,
        "count_span": "2 cups",
        "existing_boxes": [EXISTING_CUP],
        "visible_count": 1,
        "anchor": table_anchor(),
        "keep": {"k0": {"item": "a intact table", "boxes": [TABLE]}},
        "scene_objects": [],
        "new_boxes": [[500, 480, 600, 580]],
        "status": "proposed",
    }
    reply.update(changes)
    return reply


def _prompt_of(ledger: RequirementLedger) -> str:
    """The requirements' own words: enough original prompt for a double's verbatim span."""

    return ", ".join(item.text for item in ledger.requirements)


def decide(
    ledger: RequirementLedger,
    verdict_tuple: tuple[ObservationVerdict, ...],
    proposals: dict[int, EditProposal],
    reply: dict[str, Any],
    limits: PlacementLimits = LIMITS,
) -> PlacementOutcome:
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdict_tuple,
        proposals=proposals,
        policy=approved(),
        limits=limits,
    )
    assert len(plan.groups) == 1 and not plan.failures
    group = plan.groups[0]
    prompt = _prompt_of(ledger)
    decision = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, reply),
        limits,
        original_prompt=prompt,
    )
    return finalize_placements(plan, (decision,), limits, original_prompt=prompt)


def codes_for(*args: Any, **kwargs: Any) -> tuple[str, ...]:
    return decide(*args, **kwargs).review_reason_codes()


def test_placement_without_a_named_host_becomes_a_bounded_add_edit() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    outcome = decide(ledger, verdict_tuple, proposals, cat_reply())

    assert outcome.review_reason_codes() == ()
    plan = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdict_tuple, proposals=proposals, placements=outcome
        ),
        CAT_PROMPT,
    )
    assert plan.recommendation is Recommendation.EDIT
    (edit,) = plan.edits
    assert edit.operation is EditOperationKind.ADD
    assert edit.requirement_ids == (ledger.requirements[2].id,)
    (region,) = plan.regions
    assert region.kind is RegionKind.PLACEMENT and region.parent_region_id is None
    assert region.box_xyxy_norm == (0.6, 0.55, 0.8, 0.8)
    assert "lower right" in region.purpose
    assert PLACEMENT_REVISION == "PLACEMENT_REFINE_V11"
    assert PLACEMENT_REVISION in plan.coverage_notes
    reconciliation = reconcile_audit_plan(ledger, plan)
    assert reconciliation.outcome is ReconciliationOutcome.EDIT and reconciliation.edit_authorized


def test_schema_and_prompt_bind_the_object_keep_items_scene_and_negations() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    plan = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    )
    group = plan.groups[0]
    assert group.keep_indices == (0,) and group.forbidden_indices == (3,)
    assert group.relation is None
    assert group.visible_keep_indices == (0,)
    schema = placement_schema(ledger, group, LIMITS)
    assert set(schema["required"]) == {
        "object",
        "count_form",
        "count_value",
        "count_span",
        "existing_boxes",
        "visible_count",
        "keep",
        "scene_objects",
        "forbidden_conflict",
        "new_boxes",
        "status",
    }
    assert schema["properties"]["object"]["const"] == "cat"
    assert "required_total" not in schema["properties"]
    assert schema["properties"]["keep"]["properties"]["k0"]["properties"]["item"]["const"] == (
        "a bench"
    )
    assert schema["properties"]["scene_objects"]["maxItems"] == MAX_SCENE_OBJECTS
    assert schema["properties"]["forbidden_conflict"]["enum"] == ["none", "n0"]
    assert schema["properties"]["new_boxes"]["maxItems"] == MAX_ADDED_INSTANCES
    prompt, rendered_schema = render_placement_prompt(
        ledger=ledger,
        verdicts=verdict_tuple,
        proposals=proposals,
        group=group,
        limits=LIMITS,
        original_prompt=CAT_PROMPT,
        source=_manifest(),
    )
    payload = json.loads(prompt.user_text)
    assert rendered_schema == schema and prompt.stage == "audit_plan"
    assert payload["protocol_revision"] == PLACEMENT_REVISION
    assert payload["original_prompt"] == CAT_PROMPT and "required_total" not in payload
    assert payload["must_not_appear"] == [{"key": "n0", "item": "no dog"}]
    assert payload["keep_items"] == [{"key": "k0", "item": "a bench"}]
    assert "scene_objects" in prompt.system_text


def test_relation_anchor_name_and_relation_are_fixed_by_the_checked_fields() -> None:
    ledger, verdict_tuple, proposals = count_case()
    group = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    ).groups[0]
    assert (group.relation, group.anchor_name) == ("on", "a intact table")
    anchor = placement_schema(ledger, group, LIMITS)["properties"]["anchor"]
    assert anchor["required"] == ["name", "relation", "keep_item", "box"]
    assert anchor["properties"]["name"]["const"] == "a intact table"
    assert anchor["properties"]["relation"]["const"] == "on"
    # The model cannot answer another relation or anchor: both are structural slips.
    for wrong in (table_anchor(relation="above"), table_anchor(name="floor")):
        with pytest.raises(ValidationError):
            parse_placement_reply(ledger, group, LIMITS, count_reply(anchor=wrong))
    # A reply without a count reading is a structural slip as well.
    without = count_reply()
    del without["count_span"]
    with pytest.raises(ValidationError):
        parse_placement_reply(ledger, group, LIMITS, without)


def test_validate_placement_rebinds_a_forged_relation() -> None:
    """A caller-forged relation or anchor is refused by the rebinding of the group."""

    ledger = make_ledger(
        "2 cups, a table", [("count", "2 cups"), ("entity", "a table")], max_excerpt_units=8
    )
    group = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    ).groups[0]
    boxes = [[100, 100, 200, 200], [400, 100, 500, 200]]
    keep = {"k0": {"item": "a table", "boxes": [TABLE]}}
    plain = count_reply(existing_boxes=[], visible_count=0, keep=keep, new_boxes=boxes)
    del plain["anchor"]
    honest = parse_placement_reply(ledger, group, LIMITS, plain)
    assert (
        validate_placement(ledger, group, honest, LIMITS, original_prompt="2 cups, a table").code
        is None
    )
    forged = replace(group, relation="on", anchor_name="a table")
    raw = {**plain, "anchor": table_anchor(name="a table")}
    reply = parse_placement_reply(ledger, forged, LIMITS, raw)
    decision = validate_placement(ledger, forged, reply, LIMITS, original_prompt="2 cups, a table")
    assert decision.code is PlacementCode.RELATION_UNESTABLISHED


def _manifest() -> Any:
    from image_correction.vlm_prompts import ImageManifestEntry

    return ImageManifestEntry(
        label="SOURCE", image_id="source-1", sha256=SOURCE_SHA, width=8, height=8
    )


HOST = (0.25, 0.25, 0.5, 0.5)


@pytest.mark.parametrize(
    "relation,box,holds",
    [
        ("on", (0.3125, 0.125, 0.4375, 0.3125), True),
        ("on", (0.3125, 0.0625, 0.4375, 0.1875), False),  # floats above the host
        ("on", (0.3125, 0.4375, 0.4375, 0.5625), False),  # hangs below its bottom edge
        ("in", (0.3125, 0.3125, 0.4375, 0.4375), True),
        ("in", (0.5625, 0.3125, 0.6875, 0.4375), False),
        ("above", (0.3125, 0.0625, 0.4375, 0.1875), True),
        ("above", (0.3125, 0.125, 0.4375, 0.25), True),  # touches the top edge
        ("above", (0.3125, 0.1875, 0.4375, 0.3125), False),  # center on the top edge
        ("above", (0.3125, 0.125, 0.4375, 0.3125), False),  # resting on it is not above
        ("below", (0.3125, 0.5625, 0.4375, 0.6875), True),
        ("below", (0.3125, 0.5, 0.4375, 0.625), True),  # touches the bottom edge
        ("below", (0.3125, 0.4375, 0.4375, 0.5625), False),  # center on the bottom edge
        ("below", (0.3125, 0.3125, 0.4375, 0.4375), False),  # inside the anchor
        ("below", (0.3125, 0.0625, 0.4375, 0.1875), False),  # above the anchor
        ("left of", (0.0625, 0.3125, 0.1875, 0.4375), True),
        ("left of", (0.1875, 0.3125, 0.3125, 0.4375), False),
        ("left of", (0.5625, 0.3125, 0.6875, 0.4375), False),
        ("right of", (0.5625, 0.3125, 0.6875, 0.4375), True),
        ("right of", (0.4375, 0.3125, 0.5625, 0.4375), False),
        ("right of", (0.0625, 0.3125, 0.1875, 0.4375), False),
        ("next to", (0.5, 0.3125, 0.625, 0.4375), True),
        ("next to", (0.625, 0.3125, 0.75, 0.4375), False),
    ],
)
def test_each_relation_has_its_own_geometry(
    relation: Any, box: tuple[float, float, float, float], holds: bool
) -> None:
    assert _relation_holds(PlacementAnchor("table", relation, HOST), box, LIMITS) is holds


def _lamp_case(
    prompt: str, relation: str
) -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    ledger = make_ledger(
        prompt,
        [("entity", "the table"), ("relation", prompt)],
        max_excerpt_units=8,
        relations={1: (relation, 0)},
    )
    # The relation item comes first in the ledger: it starts before the entity it holds.
    return ledger, verdicts(MISSING, ABSENT), {0: add("lamp")}


def _lamp_reply(relation: str, box: list[int]) -> dict[str, Any]:
    return {
        "object": "lamp",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "a lamp",
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "the table", "relation": relation, "keep_item": "k0", "box": TABLE},
        "keep": {"k0": {"item": "the table", "boxes": []}},
        "scene_objects": [],
        "new_boxes": [box],
        "status": "proposed",
    }


def test_above_never_satisfies_on_and_on_never_satisfies_above() -> None:
    resting = [400, 500, 500, 600]
    floating = [400, 200, 500, 300]
    on = _lamp_case("a lamp on the table", "on")
    above = _lamp_case("a lamp above the table", "above")
    assert codes_for(*on, _lamp_reply("on", resting)) == ()
    assert codes_for(*on, _lamp_reply("on", floating)) == (
        PlacementCode.RELATION_UNSATISFIED.value,
    )
    assert codes_for(*above, _lamp_reply("above", floating)) == ()
    assert codes_for(*above, _lamp_reply("above", resting)) == (
        PlacementCode.RELATION_UNSATISFIED.value,
    )


@pytest.mark.parametrize(
    "reply,code",
    [
        (cat_reply(status="unresolved"), PlacementCode.UNRESOLVED),
        (cat_reply(new_boxes=[[800, 550, 600, 800]]), PlacementCode.BOX_INVALID),
        (
            cat_reply(scene_objects=[{"name": "lamp post", "box": [700, 500, 600, 700]}]),
            PlacementCode.BOX_INVALID,
        ),
        (cat_reply(new_boxes=[[300, 600, 500, 800]]), PlacementCode.TOUCHES_PROTECTED),
        (cat_reply(new_boxes=[[600, 600, 610, 610]]), PlacementCode.SIZE_OUT_OF_BOUNDS),
        (cat_reply(new_boxes=[[0, 0, 1000, 600]]), PlacementCode.SIZE_OUT_OF_BOUNDS),
        (cat_reply(forbidden_conflict="n0"), PlacementCode.CONFLICTS_WITH_NEGATION),
        (
            cat_reply(new_boxes=[[600, 550, 800, 800], [100, 100, 200, 200]]),
            PlacementCode.COUNT_INCONSISTENT,
        ),
        (cat_reply(existing_boxes=[[0, 0, 100, 100]]), PlacementCode.COUNT_INCONSISTENT),
    ],
)
def test_each_failed_check_routes_to_review_with_its_own_code(
    reply: dict[str, Any], code: PlacementCode
) -> None:
    ledger, verdict_tuple, proposals = cat_case()
    outcome = decide(ledger, verdict_tuple, proposals, reply)

    assert outcome.review_reason_codes() == (code.value,)
    plan = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdict_tuple, proposals=proposals, placements=outcome
        ),
        CAT_PROMPT,
    )
    assert plan.recommendation is Recommendation.REVIEW and not plan.edits
    assert any(code.value in question for question in plan.open_questions)


def test_a_reply_without_the_scene_object_list_is_a_schema_failure() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    group = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    ).groups[0]
    omitted = cat_reply()
    del omitted["scene_objects"]
    too_many = cat_reply(
        scene_objects=[{"name": "tree", "box": [0, 0, 50, 50]}] * (MAX_SCENE_OBJECTS + 1)
    )
    unnamed = cat_reply(scene_objects=[{"name": "", "box": [0, 0, 50, 50]}])
    for reply in (omitted, too_many, unnamed):
        with pytest.raises(ValidationError):
            parse_placement_reply(ledger, group, LIMITS, reply)


def test_scene_objects_near_the_footprint_fall_under_the_occlusion_limit() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    # The footprint would cover 75% of a lamp post that stands in the chosen place.
    covered = cat_reply(scene_objects=[{"name": "lamp post", "box": [600, 500, 700, 700]}])
    assert codes_for(ledger, verdict_tuple, proposals, covered) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )
    nearby = cat_reply(scene_objects=[{"name": "lamp post", "box": [820, 500, 900, 700]}])
    assert codes_for(ledger, verdict_tuple, proposals, nearby) == ()
    unbounded = replace(LIMITS, max_occlusion_fraction=1.0)
    assert codes_for(ledger, verdict_tuple, proposals, covered, unbounded) == ()


def test_visible_kept_object_without_boxes_is_missing_evidence() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    reply = cat_reply(keep={"k0": {"item": "a bench", "boxes": []}})
    assert codes_for(ledger, verdict_tuple, proposals, reply) == (
        PlacementCode.KEEP_EVIDENCE_MISSING.value,
    )
    # A kept object the verdict call did not see may honestly have no box.
    unseen = verdicts(ABSENT, SAT, MISSING, ABSENT)
    assert codes_for(ledger, unseen, proposals, reply) == ()


@pytest.mark.parametrize("version", ["5", "6"])
def test_unquantified_cat_beside_bench_on_v5_and_v6(version: str) -> None:
    prompt = "a cat beside the bench"
    ledger = make_ledger(
        prompt,
        [("entity", "the bench"), ("relation", prompt)],
        max_excerpt_units=8,
        relations={1: ("next to", 0)},
    )
    ledger = ledger.model_copy(update={"planner_payload_version": version})
    case = (ledger, verdicts(MISSING, ABSENT), {0: add("cat")})
    reply = {
        "object": "cat",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "a cat",
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "the bench", "relation": "next to", "keep_item": "k0", "box": BENCH},
        "keep": {"k0": {"item": "the bench", "boxes": []}},
        "scene_objects": [],
        "new_boxes": [[420, 550, 600, 750]],
        "status": "proposed",
    }
    assert codes_for(*case, reply) == ()
    no_gap = replace(LIMITS, max_adjacency_gap_fraction=0.0)
    assert codes_for(*case, reply, no_gap) == (PlacementCode.RELATION_UNSATISFIED.value,)


def test_a_second_cup_on_the_table_adds_one_hosted_instance() -> None:
    ledger, verdict_tuple, proposals = count_case()
    outcome = decide(ledger, verdict_tuple, proposals, count_reply())
    assert outcome.review_reason_codes() == ()
    plan = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdict_tuple, proposals=proposals, placements=outcome
        ),
        COUNT_PROMPT,
    )

    assert plan.recommendation is Recommendation.EDIT
    (edit,) = plan.edits
    assert edit.operation is EditOperationKind.ADD
    assert set(edit.requirement_ids) == {ledger.requirements[1].id, ledger.requirements[2].id}
    by_id = {region.id: region for region in plan.regions}
    host = by_id["region_host_0"]
    assert host.kind is RegionKind.EXISTING and host.sam_text == "a intact table"
    assert host.selection is not None and host.selection.value == "all"
    placement = by_id["region_place_0_0"]
    assert placement.parent_region_id == "region_host_0"
    assert placement.purpose.endswith(', on "a intact table".')
    assert edit.region_ids == ("region_host_0", "region_place_0_0")


def test_the_total_count_is_checked_against_the_read_number() -> None:
    ledger, verdict_tuple, proposals = count_case()
    # Two cups with one visible: exactly one may be added; a third cup is refused.
    three = count_reply(new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]])
    assert codes_for(ledger, verdict_tuple, proposals, three) == (
        PlacementCode.COUNT_INCONSISTENT.value,
    )
    # Two visible already: nothing is missing, so any addition is refused.
    enough = count_reply(existing_boxes=[EXISTING_CUP, [700, 500, 800, 600]], visible_count=2)
    assert codes_for(ledger, verdict_tuple, proposals, enough) == (
        PlacementCode.COUNT_INCONSISTENT.value,
    )
    five = count_ledger("a intact table, 5 cups on the table", "5 cups")
    over = count_reply(
        count_value=5, count_span="5 cups", new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]]
    )
    assert codes_for(*count_case(five), over) == (PlacementCode.COUNT_INCONSISTENT.value,)


def test_a_count_has_no_configured_added_instance_limit() -> None:
    # R-195: three cups are planned under the same limits as two; only the transport bound
    # of the reply (MAX_ADDED_INSTANCES) can stop a request, under its own named code.
    three = count_ledger("a intact table, 3 cups on the table", "3 cups")
    ledger, verdict_tuple, proposals = count_case(three)
    reply = count_reply(
        count_value=3, count_span="3 cups", new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]]
    )
    assert codes_for(ledger, verdict_tuple, proposals, reply) == ()
    assert "max_added_instances" not in {field.name for field in dataclass_fields(PlacementLimits)}


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"new_boxes": [[500, 480, 700, 680]]}, PlacementCode.SCALE_IMPLAUSIBLE),
        ({"new_boxes": [[500, 100, 600, 200]]}, PlacementCode.RELATION_UNSATISFIED),
        ({"new_boxes": [[230, 520, 330, 620]]}, PlacementCode.OCCLUSION_EXCEEDED),
        (
            # The cup would cover the whole coherent host it stands on.
            {
                "anchor": table_anchor(box=SMALL_HOST),
                "keep": {"k0": {"item": "a intact table", "boxes": [SMALL_HOST]}},
                "new_boxes": [SMALL_HOST],
            },
            PlacementCode.OCCLUSION_EXCEEDED,
        ),
    ],
)
def test_count_and_relation_constraints_are_enforced(
    changes: dict[str, Any], code: PlacementCode
) -> None:
    ledger, verdict_tuple, proposals = count_case()
    assert codes_for(ledger, verdict_tuple, proposals, count_reply(**changes)) == (code.value,)


def test_occlusion_is_measured_on_the_union_of_all_new_footprints() -> None:
    three = count_ledger("a intact table, 3 cups on the table", "3 cups")
    ledger, verdict_tuple, proposals = count_case(three)
    read = {"count_value": 3, "count_span": "3 cups"}
    # Each new cup covers 20% of the visible cup, together 36%: over the 30% limit.
    stacked = count_reply(**read, new_boxes=[[280, 500, 380, 600], [200, 580, 300, 680]])
    assert codes_for(ledger, verdict_tuple, proposals, stacked) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )
    apart = count_reply(**read, new_boxes=[[280, 500, 380, 600], [500, 480, 600, 580]])
    assert codes_for(ledger, verdict_tuple, proposals, apart) == ()
    # New cups may not hide each other beyond the limit either.
    overlapping = count_reply(**read, new_boxes=[[500, 480, 600, 580], [540, 480, 640, 580]])
    assert codes_for(ledger, verdict_tuple, proposals, overlapping) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )


def _two_keep_case() -> tuple[
    RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]
]:
    ledger = make_ledger(
        "a intact table, a lamp, 2 cups on the table",
        [
            ("entity", "a intact table"),
            ("entity", "a lamp"),
            ("count", "2 cups"),
            ("relation", "cups on the table"),
        ],
        relations={3: ("on", 0)},
    )
    return ledger, verdicts(SAT, SAT, WRONG, WRONG), {2: add("cup"), 3: add("cup")}


LAMP = [600, 300, 700, 600]


def _two_keep_reply(**changes: Any) -> dict[str, Any]:
    return count_reply(
        keep={
            "k0": {"item": "a intact table", "boxes": [TABLE]},
            "k1": {"item": "a lamp", "boxes": [LAMP]},
        },
        **changes,
    )


def test_only_the_verified_host_is_exempt_from_the_protected_check() -> None:
    case = _two_keep_case()
    assert LIMITS.host_match_min_iou == 0.9
    assert codes_for(*case, _two_keep_reply(new_boxes=[[400, 480, 500, 580]])) == ()
    # The lamp is a second kept item: it stays protected although the table is exempt.
    assert codes_for(*case, _two_keep_reply(new_boxes=[[620, 480, 720, 580]])) == (
        PlacementCode.TOUCHES_PROTECTED.value,
    )
    # keep_item naming the lamp as host verifies nothing, so the table stays protected.
    wrong_item = _two_keep_reply(
        anchor=table_anchor(keep_item="k1"), new_boxes=[[400, 480, 500, 580]]
    )
    assert codes_for(*case, wrong_item) == (PlacementCode.TOUCHES_PROTECTED.value,)
    # A kept table box that does not match the anchor box is not the verified host.
    shifted = _two_keep_reply(
        anchor=table_anchor(box=[0, 600, 1000, 1000]), new_boxes=[[400, 620, 500, 720]]
    )
    assert codes_for(*case, shifted) == (PlacementCode.TOUCHES_PROTECTED.value,)
    # The kept item must be the anchor ENTITY itself (Opus N2): a table lamp is another object,
    # so naming it as the host of "the table" exempts nothing.
    lamp_case = make_ledger(
        "a table lamp, 2 cups on the table",
        [
            ("entity", "a table lamp"),
            ("entity", "the table"),
            ("count", "2 cups"),
            ("relation", "cups on the table"),
        ],
        relations={3: ("on", 1)},
    )
    lamp_reply = count_reply(
        anchor=table_anchor(name="the table"),
        keep={
            "k0": {"item": "a table lamp", "boxes": [TABLE]},
            "k1": {"item": "the table", "boxes": []},
        },
        new_boxes=[[400, 480, 500, 580]],
    )
    lamp_verdicts = verdicts(SAT, WRONG, WRONG, ABSENT)
    lamp_proposals = {1: add("cup"), 2: add("cup")}
    assert codes_for(lamp_case, lamp_verdicts, lamp_proposals, lamp_reply) == (
        PlacementCode.TOUCHES_PROTECTED.value,
    )
    # Next to the table is no host relation: touching the kept table is refused.
    beside = make_ledger(
        "a intact table, a cup next to the table",
        [("entity", "a intact table"), ("relation", "a cup next to the table")],
        relations={1: ("next to", 0)},
        max_excerpt_units=8,
    )
    reply = count_reply(
        count_form="unquantified",
        count_value=1,
        count_span="a cup",
        existing_boxes=[],
        visible_count=0,
        anchor=table_anchor(relation="next to", box=[0, 450, 600, 1000]),
        keep={"k0": {"item": "a intact table", "boxes": [[0, 450, 600, 1000]]}},
        new_boxes=[[550, 600, 650, 700]],
    )
    assert codes_for(beside, verdicts(SAT, MISSING), {1: add("cup")}, reply) == (
        PlacementCode.TOUCHES_PROTECTED.value,
    )


def test_host_overlap_still_counts_against_the_occlusion_limit() -> None:
    ledger, verdict_tuple, proposals = count_case()
    # 28% of a coherent host: within 0.3, over 0.2.
    coherent = count_reply(
        anchor=table_anchor(box=[400, 400, 700, 700]),
        keep={"k0": {"item": "a intact table", "boxes": [[400, 400, 700, 700]]}},
        new_boxes=[[500, 490, 650, 660]],
    )
    assert codes_for(ledger, verdict_tuple, proposals, coherent) == ()
    strict = replace(LIMITS, max_occlusion_fraction=0.2)
    assert codes_for(ledger, verdict_tuple, proposals, coherent, strict) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )


def test_occlusion_and_scale_limits_follow_configuration() -> None:
    ledger, verdict_tuple, proposals = count_case()
    # Covers 16% of the visible cup: under the 0.3 default, over a 0.1 override.
    reply = count_reply(new_boxes=[[280, 520, 380, 620]])
    assert codes_for(ledger, verdict_tuple, proposals, reply) == ()
    strict = replace(LIMITS, max_occlusion_fraction=0.1)
    assert codes_for(ledger, verdict_tuple, proposals, reply, strict) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )
    # Twice the visible cup's area: allowed at ratio 3, refused at ratio 1.5.
    larger = count_reply(new_boxes=[[500, 480, 641, 621]])
    assert codes_for(ledger, verdict_tuple, proposals, larger) == ()
    tight = replace(LIMITS, max_instance_scale_ratio=1.5)
    assert codes_for(ledger, verdict_tuple, proposals, larger, tight) == (
        PlacementCode.SCALE_IMPLAUSIBLE.value,
    )
    # 11% of the footprint rests on the host: refused at 0.2, accepted at 0.1.
    edge = count_reply(new_boxes=[[500, 370, 600, 460]])
    assert codes_for(ledger, verdict_tuple, proposals, edge) == (
        PlacementCode.RELATION_UNSATISFIED.value,
    )
    loose = replace(LIMITS, min_host_contact_fraction=0.1)
    assert codes_for(ledger, verdict_tuple, proposals, edge, loose) == ()
    # A footprint as intact as its coherent host passes only when occlusion is unbounded.
    covering = count_reply(
        anchor=table_anchor(box=SMALL_HOST),
        keep={"k0": {"item": "a intact table", "boxes": [SMALL_HOST]}},
        new_boxes=[[495, 495, 595, 590]],
    )
    unbounded = replace(LIMITS, max_occlusion_fraction=1.0)
    assert codes_for(ledger, verdict_tuple, proposals, covering, unbounded) == (
        PlacementCode.SCALE_IMPLAUSIBLE.value,
    )


def test_size_bounds_follow_configuration() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    reply = cat_reply(new_boxes=[[600, 550, 650, 600]])  # 0.0025 of the image
    assert codes_for(ledger, verdict_tuple, proposals, reply) == ()
    raised = replace(LIMITS, min_box_area_fraction=0.01)
    assert codes_for(ledger, verdict_tuple, proposals, reply, raised) == (
        PlacementCode.SIZE_OUT_OF_BOUNDS.value,
    )
    default = cat_reply()  # 0.05 of the image
    assert codes_for(ledger, verdict_tuple, proposals, default) == ()
    lowered = replace(LIMITS, max_box_area_fraction=0.04)
    assert codes_for(ledger, verdict_tuple, proposals, default, lowered) == (
        PlacementCode.SIZE_OUT_OF_BOUNDS.value,
    )


def test_finalize_never_accepts_a_second_decision_whatever_its_geometry() -> None:
    """I1: with one kind per human plan, two hand-built decisions are both refused.

    The Attempt 2 cross-group geometry (occlusion and protected boxes between groups)
    is gone because no human plan can hold a second group; this row proves a caller cannot
    bring it back by building the decisions by hand.
    """
    ledger, verdict_tuple, proposals = cat_case()
    plan = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    )
    group = plan.groups[0]
    other = replace(group, slot=1, target="dog bowl")
    box = (0.6, 0.55, 0.8, 0.8)
    apart = (0.1, 0.1, 0.2, 0.2)

    def accepted(owner: PlacementGroup, footprint: tuple[float, float, float, float]) -> Any:
        return PlacementDecision(owner, None, None, (footprint,), reading=READ_ONE)

    def finalized(*decisions: PlacementDecision) -> PlacementOutcome:
        return finalize_placements(plan, decisions, LIMITS, original_prompt=CAT_PROMPT)

    single = finalized(accepted(group, box))
    assert [item.code for item in single.decisions] == [None]
    for first_box, second_box in ((box, box), (box, apart), (apart, box)):
        outcome = finalized(accepted(group, first_box), accepted(other, second_box))
        assert [item.code for item in outcome.decisions] == [PlacementCode.TARGET_AMBIGUOUS] * 2
        assert not outcome.accepted()
    # A decision that already failed keeps its own code beside the refused one.
    failed = PlacementDecision(other, PlacementCode.UNRESOLVED)
    outcome = finalized(accepted(group, box), failed)
    assert [item.code for item in outcome.decisions] == [
        PlacementCode.TARGET_AMBIGUOUS,
        PlacementCode.UNRESOLVED,
    ]


def test_grouping_records_why_no_placement_call_is_made() -> None:
    ledger, verdict_tuple, proposals = cat_case()

    def codes(**kwargs: Any) -> dict[int, PlacementCode]:
        arguments: dict[str, Any] = {
            "ledger": ledger,
            "verdicts": verdict_tuple,
            "proposals": proposals,
            "policy": approved(),
            "limits": LIMITS,
            **kwargs,
        }
        plan = placement_groups(**arguments)
        assert not plan.groups
        return dict(plan.failures)

    assert codes(limits=None) == {2: PlacementCode.NOT_CONFIGURED}
    assert codes(policy=approved(placement_approval="review_required")) == {
        2: PlacementCode.NOT_PERMITTED
    }
    assert codes(verdicts=verdicts(HIDDEN, SAT, MISSING, ABSENT)) == {
        2: PlacementCode.NOT_ATTEMPTED
    }
    negative = {**proposals, 3: add("dog")}
    assert codes(
        verdicts=verdicts(SAT, SAT, MISSING, WRONG),
        proposals=negative,
    ) == {2: PlacementCode.NOT_ATTEMPTED, 3: PlacementCode.NEGATIVE_REQUIREMENT}
    scene = {**proposals, 1: add("park")}
    assert codes(verdicts=verdicts(SAT, WRONG, MISSING, ABSENT), proposals=scene) == {
        1: PlacementCode.KIND_UNSUPPORTED,
        2: PlacementCode.NOT_ATTEMPTED,
    }
    two = {**proposals, 0: add("bench")}
    assert codes(verdicts=verdicts(MISSING, SAT, MISSING, ABSENT), proposals=two) == {
        0: PlacementCode.LIMIT_EXCEEDED,
        2: PlacementCode.LIMIT_EXCEEDED,
    }
    # A model's target label is not reinterpreted by comparing its spelling to prose.
    model_named = placement_groups(
        ledger=ledger,
        verdicts=verdict_tuple,
        proposals={2: add("dog")},
        policy=approved(),
        limits=LIMITS,
    )
    assert model_named.groups[0].target == "dog"


def test_already_ok_for_a_violated_negation_spends_no_placement_call() -> None:
    ledger, _, proposals = cat_case()
    already_ok = EditProposal("already_ok", "dog", None, "Nothing to change.")
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, SAT, MISSING, WRONG),
        proposals={**proposals, 3: already_ok},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups and dict(plan.failures) == {2: PlacementCode.NOT_ATTEMPTED}
    # The same proposal for a positive requirement is a real override and costs nothing.
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(WRONG, SAT, MISSING, ABSENT),
        proposals={**proposals, 0: EditProposal("already_ok", "bench", None, "Fine.")},
        policy=approved(),
        limits=LIMITS,
    )
    assert len(plan.groups) == 1 and not plan.failures


def test_model_conflict_evidence_refuses_a_target_without_a_substring_veto() -> None:
    ledger = make_ledger(
        "a bench, a cat, no lakeside cat",
        [("entity", "a bench"), ("entity", "a cat"), ("negative", "no lakeside cat")],
        negation_quotes={2: "no lakeside cat"},
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING, ABSENT),
        proposals={1: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert len(plan.groups) == 1
    assert codes_for(
        ledger,
        verdicts(SAT, MISSING, ABSENT),
        {1: add("cat")},
        cat_reply(forbidden_conflict="n0"),
    ) == (PlacementCode.CONFLICTS_WITH_NEGATION.value,)


@pytest.mark.parametrize(
    "relations,code",
    [
        ({1: ("other", 0)}, PlacementCode.RELATION_UNSUPPORTED),
        (None, PlacementCode.RELATION_UNESTABLISHED),
    ],
    ids=["no-closed-value-fits", "no-checked-reading"],
)
def test_unread_relations_route_to_review_before_any_call(
    relations: dict[int, tuple[str, int]] | None, code: PlacementCode
) -> None:
    prompt = "a intact table, a cup behind the table"
    ledger = make_ledger(
        prompt,
        [("entity", "a intact table"), ("relation", "a cup behind the table")],
        max_excerpt_units=8,
        relations=relations,
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING),
        proposals={1: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups and dict(plan.failures) == {1: code}


def test_model_anchor_identity_is_bound_by_id_not_target_spelling() -> None:
    ledger = make_ledger(
        "a dog, the dog is left of the cat",
        [
            ("entity", "a dog"),
            ("entity", "the cat"),
            ("relation", "the dog is left of the cat"),
        ],
        max_excerpt_units=8,
        relations={2: ("left of", 1)},
    )
    assert [item.text for item in ledger.requirements][1] == "the dog is left of the cat"
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING, SAT),
        proposals={1: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert len(plan.groups) == 1
    assert plan.groups[0].anchor_name == "the cat"


def test_negative_requirement_never_becomes_an_add_edit() -> None:
    ledger, _, _ = cat_case()
    verdict_tuple = verdicts(SAT, SAT, SAT, WRONG)
    proposals = {3: add("dog")}
    outcome = finalize_placements(
        placement_groups(
            ledger=ledger,
            verdicts=verdict_tuple,
            proposals=proposals,
            policy=approved(),
            limits=LIMITS,
        ),
        (),
        LIMITS,
        original_prompt=CAT_PROMPT,
    )
    plan = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdict_tuple, proposals=proposals, placements=outcome
        ),
        CAT_PROMPT,
    )
    assert plan.recommendation is Recommendation.REVIEW and not plan.edits
    assert outcome.review_reason_codes() == (PlacementCode.NEGATIVE_REQUIREMENT.value,)


def test_location_phrase_names_the_box_position() -> None:
    assert location_phrase((0.4, 0.4, 0.6, 0.6)) == "in the center of the image"
    assert location_phrase((0.0, 0.0, 0.2, 0.2)) == "in the upper left part of the image"
    assert location_phrase((0.4, 0.8, 0.6, 1.0)) == "in the lower center part of the image"


def test_placement_limits_reject_values_outside_their_bounds() -> None:
    for changes in (
        {"max_placements_per_audit": 0},
        {"max_placements_per_audit": -1},
        {"max_placements_per_audit": True},
        {"max_schema_repairs": 2},
        {"min_box_area_fraction": 0.3},
        {"max_occlusion_fraction": math.nan},
        {"min_host_contact_fraction": 0.0},
        {"host_match_min_iou": 0.0},
        {"host_match_min_iou": 1.5},
        {"host_match_min_iou": math.nan},
        {"max_adjacency_gap_fraction": 1.5},
        {"max_instance_scale_ratio": 0.5},
        {"request_timeout_seconds": math.inf},
        {"max_placement_context_bytes": 0},
    ):
        with pytest.raises(ValueError):
            replace(LIMITS, **changes)


def test_placement_group_is_an_immutable_value() -> None:
    group = PlacementGroup(0, "cat", (2,), (0,), (3,))
    assert group.relation is None
    with pytest.raises(AttributeError):
        group.target = "dog"  # type: ignore[misc]


def _service(root: Path, transport: ScriptedTransport, limits: PlacementLimits | None) -> Any:
    from contextlib import contextmanager

    from image_correction.audit_service import QwenAuditService
    from image_correction.paths import ProjectPaths
    from image_correction.vlm_prompts import VlmPromptRenderer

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
        placement=limits,
    )


def _invocation(root: Path, policy: CorrectionPolicy, name: str = "placement-audit") -> Any:
    request, source = request_and_source(root, name)
    request = request.model_copy(update={"original_prompt": CAT_PROMPT, "policy": policy})
    return AuditInvocation(
        request=request,
        source_image=source,
        change_kind_ceiling=UNGATED_CHANGE_KINDS,
        trusted_requirement_ledger=cat_ledger(),
    )


def _scripted_cat_calls(target: str = "cat") -> list[str]:
    observed = {
        "r0": {"requirement": "a bench", "evidence": "A bench.", "answer": "yes - clearly shown"},
        "r1": {"requirement": "in a park", "evidence": "A park.", "answer": "yes - clearly shown"},
        "r2": {"requirement": "a cat", "evidence": "No cat.", "answer": "no - missing"},
        "r3": {
            "requirement": "must NOT appear: no dog",
            "evidence": "No dog.",
            "answer": "yes - it is absent",
        },
    }
    proposed = {
        "r2": {
            "requirement": "a cat",
            "instruction": "Add a cat sitting on the grass.",
            "action": "add_missing_object",
            "target": target,
            "selection": "one",
        }
    }
    return [json.dumps(observed), json.dumps(proposed)]


def reviewed(**changes: Any) -> CorrectionPolicy:
    # R3: only the review_required (F4 proposal) path spends a placement call.
    return approved(placement_approval="review_required", **changes)


def test_approved_scope_spends_no_placement_call_and_routes_to_review(project_tmp: Path) -> None:
    # R3 (user decision 148): no policy places autonomously; even an implicit total of
    # one needs a human SOURCE-count attestation that only an F4 decision carries.
    transport = ScriptedTransport(_scripted_cat_calls())
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )
    assert len(transport.calls) == 2
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)
    assert execution.placement_proposal is None


def test_service_spends_one_placement_call_with_its_own_timeout(project_tmp: Path) -> None:
    transport = ScriptedTransport([*_scripted_cat_calls(), json.dumps(cat_reply())])
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, reviewed(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 3
    assert transport.calls[0]["timeout_seconds"] == 60.0
    assert transport.calls[2]["timeout_seconds"] == LIMITS.request_timeout_seconds
    assert transport.calls[2]["response_schema"]["properties"]["object"]["const"] == "cat"
    assert "scene_objects" in transport.calls[2]["response_schema"]["required"]
    # The accepted reply becomes a frozen, non-executable proposal; the plan reviews.
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)
    assert execution.placement_proposal is not None
    assert len(execution.raw_response_artifacts) == 3
    assert execution.qwen_live_receipt is not None
    assert (
        execution.qwen_live_receipt.response_sha256 == execution.raw_response_artifacts[-1].sha256
    )
    # Decision 502: the models that answered every call of the placement, not only the last.
    assert execution.answerers == (execution.qwen_live_receipt.model_id,)


def test_service_budget_refusal_does_not_read_the_model_target_label(project_tmp: Path) -> None:
    transport = ScriptedTransport(_scripted_cat_calls(target="dog"))
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )
    assert len(transport.calls) == 2
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)


def _repair_envelope(payload: dict[str, Any]) -> str:
    return json.dumps({"repair_status": "repaired", "repaired": payload, "reason": "Added status."})


def test_one_bounded_schema_repair_recovers_a_structural_slip(project_tmp: Path) -> None:
    broken = cat_reply()
    del broken["scene_objects"]
    transport = ScriptedTransport(
        [*_scripted_cat_calls(), json.dumps(broken), _repair_envelope(cat_reply())]
    )
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, reviewed(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 4
    assert transport.calls[3]["timeout_seconds"] == LIMITS.request_timeout_seconds
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.placement_proposal is not None
    assert len(execution.raw_response_artifacts) == 4
    assert execution.qwen_live_receipt is not None
    assert execution.answerers == (execution.qwen_live_receipt.model_id,)


@pytest.mark.parametrize(
    "limits,policy_calls",
    [(replace(LIMITS, max_schema_repairs=0), 1), (LIMITS, 0)],
)
def test_no_repair_budget_routes_a_broken_reply_to_review(
    project_tmp: Path, limits: PlacementLimits, policy_calls: int
) -> None:
    broken = cat_reply()
    del broken["scene_objects"]
    transport = ScriptedTransport([*_scripted_cat_calls(), json.dumps(broken)])
    execution: AuditExecution = _service(project_tmp, transport, limits).audit(
        _invocation(project_tmp, reviewed(max_extra_vlm_calls=policy_calls))
    )

    assert len(transport.calls) == 3
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)
    assert len(execution.raw_response_artifacts) == 3


@pytest.mark.parametrize(
    "policy_calls",
    [{"max_extra_vlm_calls": 1}, {"extra_vlm_calls_unlimited": True}],
    ids=["one", "unlimited"],
)
def test_failed_repair_routes_to_review_and_keeps_both_replies(
    project_tmp: Path, policy_calls: dict[str, Any]
) -> None:
    # None is an unlimited policy (decision 457): the configured repair is spent and counted.
    broken = cat_reply()
    del broken["status"]
    transport = ScriptedTransport(
        [*_scripted_cat_calls(), json.dumps(broken), _repair_envelope(broken)]
    )
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, reviewed(**policy_calls))
    )

    assert len(transport.calls) == 4
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)
    assert len(execution.raw_response_artifacts) == 4


def test_an_unresolved_call_limit_refuses_the_audit_before_any_call(
    project_tmp: Path,
) -> None:
    # Decision 457: a policy admission never resolved is not "unlimited"; no Qwen call is made.
    transport = ScriptedTransport(_scripted_cat_calls())
    with pytest.raises(AuditExecutionError) as caught:
        _service(project_tmp, transport, LIMITS).audit(
            _invocation(project_tmp, reviewed(max_extra_vlm_calls=None))
        )

    assert caught.value.code == "extra_vlm_calls_unresolved"
    assert not transport.calls


def _bench_and_cat_calls() -> list[str]:
    observed = json.loads(_scripted_cat_calls()[0])
    observed["r0"].update(evidence="No bench.", answer="no - missing")
    proposed = json.loads(_scripted_cat_calls()[1])
    proposed["r0"] = {
        "requirement": "a bench",
        "instruction": "Add a park bench.",
        "action": "add_missing_object",
        "target": "bench",
        "selection": "one",
    }
    return [json.dumps(observed), json.dumps(proposed)]


def test_two_objects_spend_no_placement_call_and_review(project_tmp: Path) -> None:
    """I1 at the service level: human F4 places one kind, so a bench and a cat spend no call."""
    transport = ScriptedTransport(_bench_and_cat_calls())
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 2
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.LIMIT_EXCEEDED.value,)
    assert len(execution.raw_response_artifacts) == 2


def test_placement_transport_failure_still_fails_the_audit(project_tmp: Path) -> None:
    class FailingThirdCall(ScriptedTransport):
        def create_completion(self, **kwargs: Any) -> dict[str, Any]:
            if len(self.calls) == 2:
                self.calls.append(kwargs)
                raise ConnectionError("endpoint went away")
            return super().create_completion(**kwargs)

    transport = FailingThirdCall(_scripted_cat_calls())
    with pytest.raises(AuditExecutionError) as caught:
        _service(project_tmp, transport, LIMITS).audit(
            _invocation(project_tmp, reviewed(max_extra_vlm_calls=1))
        )
    assert caught.value.code == "service_unavailable"
    assert len(caught.value.artifacts) == 2


def test_without_placement_settings_no_call_is_made(project_tmp: Path) -> None:
    transport = ScriptedTransport(_scripted_cat_calls())
    execution: AuditExecution = _service(project_tmp, transport, None).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )
    assert len(transport.calls) == 2
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.NOT_CONFIGURED.value,)


def test_placement_requires_the_observation_first_protocol(project_tmp: Path) -> None:
    from image_correction.audit_service import QwenAuditService
    from image_correction.paths import ProjectPaths
    from image_correction.vlm_prompts import VlmPromptRenderer

    with pytest.raises(ValueError, match="observation-first"):
        QwenAuditService(
            paths=ProjectPaths(project_tmp),
            renderer=VlmPromptRenderer(ROOT),
            client_context=cast(Any, None),
            protocol="full_audit_plan_v06",
            placement=LIMITS,
        )


def test_client_timeout_override_can_only_shorten_the_configured_timeout(
    project_tmp: Path,
) -> None:
    transport = ScriptedTransport([json.dumps({"ok": True}), json.dumps({"ok": True})])
    client = QwenClient(
        project_root=project_tmp,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen35-2b"),
        transport=transport,
    )
    _, source = request_and_source(project_tmp, "timeout-cap")
    prompt = render_placement_prompt(
        ledger=cat_ledger(),
        verdicts=cat_case()[1],
        proposals=cat_case()[2],
        group=placement_groups(
            ledger=cat_ledger(),
            verdicts=cat_case()[1],
            proposals=cat_case()[2],
            policy=approved(),
            limits=LIMITS,
        ).groups[0],
        limits=LIMITS,
        original_prompt=CAT_PROMPT,
        source=source.manifest,
    )[0]
    with client:
        client.request_validated(
            prompt=prompt,
            images=(source,),
            owner_run_id="timeout-cap",
            validator=dict,
            timeout_seconds=500.0,
        )
        for invalid in (0.0, -1.0, math.nan, True):
            with pytest.raises(ValueError, match="timeout_seconds"):
                client.request_validated(
                    prompt=prompt,
                    images=(source,),
                    owner_run_id="timeout-cap",
                    validator=dict,
                    timeout_seconds=cast(float, invalid),
                )
    assert transport.calls[0]["timeout_seconds"] == 60.0


class ReviewAuditor(gate_tests.ScriptedAuditor):
    """Labeled test double: a REVIEW plan that carries placement reason codes."""

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        execution = super().audit(invocation)
        payload = execution.plan.model_dump(mode="json")
        payload.update(
            entities=[],
            regions=[],
            edits=[],
            recommendation="review",
            open_questions=["Requirement needs an object added (placement_unresolved)."],
        )
        plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
        assert invocation.trusted_requirement_ledger is not None
        return replace(
            execution,
            plan=plan,
            reconciliation=reconcile_audit_plan(invocation.trusted_requirement_ledger, plan),
            review_reason_codes=("placement_unresolved", "not a code!", "placement_box_invalid"),
        )


@pytest.mark.asyncio
async def test_gate_keeps_only_valid_placement_codes_in_the_review_outcome(
    tmp_path: Path,
) -> None:
    outcome = await gate_tests._coordinator(ReviewAuditor()).run(
        gate_tests._gate_invocation(tmp_path)
    )

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes[1:] == ("placement_unresolved", "placement_box_invalid")
    assert "not a code!" not in outcome.reason_codes


def _hosted_plan(
    placement_box: tuple[float, float, float, float],
) -> tuple[ReviewedPlanReplay, CorrectionPolicy]:
    ledger = make_ledger(
        CUP_PROMPT,
        [("entity", "a intact table"), ("relation", "a cup on the table")],
        max_excerpt_units=8,
        relations={1: ("on", 0)},
    )
    assert [item.text for item in ledger.requirements] == ["a intact table", "a cup on the table"]
    verdict_tuple = verdicts(SAT, MISSING)
    proposals = {1: add("cup")}
    policy = approved()
    plan = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=policy, limits=LIMITS
    )
    # The decision is constructed directly so the box fits the 8x8 support fixture.
    decision = PlacementDecision(
        plan.groups[0],
        None,
        PlacementAnchor("a intact table", "on", (0.0, 0.5, 1.0, 1.0)),
        (placement_box,),
        reading=READ_ONE,
    )
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdict_tuple,
        proposals=proposals,
        placements=finalize_placements(plan, (decision,), LIMITS, original_prompt=CUP_PROMPT),
    )
    audit = validate_plan(payload, CUP_PROMPT, policy)
    provenance = ReviewedPlanProvenance(
        replay_id="replay-c2",
        plan_id="plan-c2",
        evidence_source=PlannerEvidenceSource.QWEN_LIVE,
        planner_provider_id="qwen-requirement-planner",
        planner_model_id="qwen3.5-2b",
        # The reviewed-plan provenance wire names the audit contract revision.
        prompt_revision="V06",
        prompt_sha256=hashlib.sha256(CUP_PROMPT.encode()).hexdigest(),
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        plan_sha256=canonical_plan_sha256(audit),
        reviewed=True,
        frozen=True,
        reviewed_by="reviewer-1",
    )
    return ReviewedPlanReplay(plan=audit, provenance=provenance), policy


def _support_request(
    placement_box: tuple[float, float, float, float], mask: MaskTransport
) -> SupportAssemblyRequest:
    replay, policy = _hosted_plan(placement_box)
    # R3 semantic authority applies to additions even when the old fixture had scope approval.
    policy = policy.model_copy(update={"placement_approval": "review_required"})
    evidence = SupportAssemblyEvidence(
        evidence_id="support-evidence-c2",
        plan_sha256=replay.provenance.plan_sha256,
        source_image_id="source-1",
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        policy_sha256=assembly_module.policy_sha256(policy),
        reviewed_by="reviewer-1",
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        approved_placement_region_ids=frozenset({"region_place_0_0"}),
        approved_global_region_ids=frozenset(),
    )
    return SupportAssemblyRequest(
        job_id="job-c2",
        source_image_id="source-1",
        source_bytes=SOURCE,
        reviewed_plan=replay,
        capabilities=_capabilities(mask),
        policy=policy,
        evidence=evidence,
        expected_sam_provenance=_sam_provenance(),
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
    )


def _frozen_support_request(
    placement_box: tuple[float, float, float, float],
    mask: MaskTransport,
    host_masks: tuple[bytes, ...],
) -> SupportAssemblyRequest:
    """Production path: a frozen support preview plus a plural approval of the exact host set."""
    request = replace(
        _support_request(placement_box, mask),
        support_preview_settings=SupportPreviewSettings(
            envelope_dilation_px=0,
            max_envelope_fraction=1.0,
            max_plural_candidates=8,
            preview_max_side=6,
            expected_external_sam_provenance=None,
            relation_envelope_mode="disabled",
            same_instance_min_overlap=0.5,
            relation_envelope_fraction_ceiling=0.4,
        ),
    )
    assert request.evidence is not None
    # A private double builds the preview; the assembly below must not call SAM again.
    payload = create_support_preview(
        request,
        SamExecutor(host_masks, status="detected" if host_masks else "not_detected"),
        max_bytes=1_000_000,
    )
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    approvals = {
        region.region_id: PluralCandidateApproval(
            region_id=region.region_id,
            candidate_ids=region.candidate_ids,
            sam_response_sha256=preview.sam_response_sha256,
            approve_envelope=False,
            envelope_sha256=None,
        )
        for region in preview.regions
        if region.candidate_ids
    }
    evidence = replace(
        request.evidence,
        preview_artifact_id="preview-c2",
        preview_sha256=hashlib.sha256(payload).hexdigest(),
        plural_candidates=approvals,
    )
    return replace(request, evidence=evidence, frozen_support_preview=payload)


ON_TABLE = (0.25, 0.375, 0.625, 0.75)  # 3 x 3 = 9 pixels on the 8 x 8 fixture
# dev.yaml's configured placement_planning.min_host_contact_fraction.
DEV_HOST_CONTACT = 0.2


def _support_placement_authority(request: SupportAssemblyRequest) -> RegistryResolvedPlacement:
    """Labelled capability double; registry/attestation tests prove real resolution separately."""
    assert request.evidence is not None and request.capabilities is not None
    now = datetime.now(UTC)
    return RegistryResolvedPlacement(
        job_id=request.job_id,
        actor_id="reviewer-1",
        proposal_id="proposal-c2",
        proposal_sha256="a" * 64,
        config_sha256=request.reviewed_plan.provenance.config_sha256,
        policy_sha256=assembly_module.policy_sha256(request.policy),
        plan_sha256=request.reviewed_plan.provenance.plan_sha256,
        edit_ids=frozenset(edit.id for edit in request.reviewed_plan.plan.edits),
        region_ids=request.evidence.approved_placement_region_ids,
        deadline_at=now + timedelta(minutes=1),
        evaluated_at=now,
        service_id="editor-c2",
        capability_id=request.capabilities.capability_id,
        editor_seed=request.editor_seed,
        _key=_PLACEMENT_RESOLUTION_KEY,
    )


def _assemble(
    placement_box: tuple[float, float, float, float],
    mask: MaskTransport,
    executor: SamExecutor,
    contact: float | None = DEV_HOST_CONTACT,
) -> Any:
    # The frozen preview carries the host masks; the live executor must stay unused.
    request = _frozen_support_request(placement_box, mask, executor.masks)
    return assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        min_host_contact_fraction=contact,
        placement_authority=_support_placement_authority(request),
    )


def test_hosted_addition_still_refuses_without_exact_placement_authority() -> None:
    request = _frozen_support_request(ON_TABLE, MaskTransport.NATIVE_MASK, (_mask((0, 4, 8, 8)),))
    work = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        min_host_contact_fraction=DEV_HOST_CONTACT,
    )
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"
    assert work.edit_request is None


def test_native_mask_editor_gets_only_the_placement_footprint() -> None:
    executor = SamExecutor((_mask((0, 4, 8, 8)),))
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, executor)

    assert work.support_status is SupportStatus.READY and executor.calls == 0
    request = work.edit_request
    assert request is not None and request.native_mask is not None
    assert request.native_mask.region_ids == ("region_place_0_0",)
    support = validate_mask_png(request.native_mask.image.data, width=8, height=8)
    host = validate_mask_png(_mask((0, 4, 8, 8)), width=8, height=8)
    assert support.area_pixels < host.area_pixels
    kinds = {item.region_id: item.support_kind for item in request.regions}
    assert kinds == {
        "region_host_0": RegionSupportKind.VISIBLE,
        "region_place_0_0": RegionSupportKind.PLACEMENT,
    }


def test_soft_hint_editor_gets_the_footprint_as_a_region_guide() -> None:
    executor = SamExecutor((_mask((0, 4, 8, 8)),))
    work = _assemble(ON_TABLE, MaskTransport.VISUAL_HINT, executor)
    request = work.edit_request
    assert request is not None and request.native_mask is None
    assert request.region_guide is not None
    assert request.region_guide.region_ids == ("region_place_0_0",)


def test_maskless_editor_gets_the_location_in_words_only() -> None:
    executor = SamExecutor((_mask((0, 4, 8, 8)),))
    work = _assemble(ON_TABLE, MaskTransport.NONE, executor)
    request = work.edit_request
    assert request is not None
    assert request.native_mask is None and request.region_guide is None
    placement = next(item for item in request.regions if item.region_id == "region_place_0_0")
    assert placement.description == (
        'Future footprint for the added cup, in the center of the image, on "a intact table".'
    )


def test_footprint_off_the_sam_host_routes_to_review() -> None:
    executor = SamExecutor((_mask((6, 0, 8, 8)),))
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, executor)
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "support_empty_host_intersection"
    assert work.edit_request is None


def test_one_pixel_graze_of_the_sam_host_routes_to_review_under_dev_settings() -> None:
    # Sol S2, the original Attempt 1 R7 case: one of the 9 footprint pixels (11%) lies
    # on the SAM host. dev.yaml's configured 20% refuses it.
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    contact = placement_host_contact_fraction(dev)
    assert contact == DEV_HOST_CONTACT
    executor = SamExecutor((_mask((2, 3, 3, 4)),))
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, executor, contact)
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "support_insufficient_host_contact"
    assert work.edit_request is None


def test_the_configured_host_contact_is_applied_to_the_sam_host_mask() -> None:
    graze = _mask((2, 3, 3, 4))  # 1 of 9 footprint pixels: 11%
    # At configured 10% the 11% contact passes; any value above 11% refuses it.
    floor = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor((graze,)), 0.1)
    assert floor.support_status is SupportStatus.READY
    raised = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor((graze,)), 0.12)
    assert raised.support_reason_code == "support_insufficient_host_contact"
    # 6 of 9 pixels (67%) rest on the host: accepted at 0.5, refused at 0.7.
    host = _mask((0, 4, 8, 8))
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor((host,)), 0.5)
    assert work.support_status is SupportStatus.READY
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor((host,)), 0.7)
    assert work.support_reason_code == "support_insufficient_host_contact"


def test_hosted_placement_without_configured_contact_routes_to_review_before_sam() -> None:
    executor = SamExecutor((_mask((0, 4, 8, 8)),))
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, executor, None)
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "placement_host_contact_unconfigured"
    assert executor.calls == 0


def test_hosted_placement_with_an_all_host_and_no_frozen_preview_refuses_before_sam() -> None:
    executor = SamExecutor((_mask((0, 4, 8, 8)),))
    request = _support_request(ON_TABLE, MaskTransport.NATIVE_MASK)
    assert request.evidence is not None and request.evidence.preview_artifact_id is None
    assert any(item.selection is RegionSelection.ALL for item in request.reviewed_plan.plan.regions)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        min_host_contact_fraction=DEV_HOST_CONTACT,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "sam_frozen_preview_missing"
    assert work.edit_request is None and executor.calls == 0


@pytest.mark.parametrize("contact", [0.0, 1.5, True, math.nan])
def test_host_contact_outside_the_mathematical_domain_is_refused(contact: Any) -> None:
    with pytest.raises(ValueError, match="host contact fraction"):
        _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor(()), contact)
    with pytest.raises(ValueError, match="host contact fraction is invalid"):
        replace(LIMITS, min_host_contact_fraction=contact)


def test_host_contact_below_the_old_floor_accepts_the_configured_value() -> None:
    assert replace(LIMITS, min_host_contact_fraction=0.05).min_host_contact_fraction == 0.05
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor(()), 0.05)
    assert work.support_reason_code == "plural_candidate_approval_incomplete"


def test_reviewed_composer_passes_its_configured_host_contact() -> None:
    from image_correction.correction_composition import ReviewedCorrectionComposer

    def compose(contact: float | None) -> Any:
        composer = ReviewedCorrectionComposer(
            route_resolver=lambda _capabilities: None,
            sam_executor=SamExecutor((_mask((2, 3, 3, 4)),)),
            min_host_contact_fraction=contact,
        )
        request = _frozen_support_request(
            ON_TABLE, MaskTransport.NATIVE_MASK, (_mask((2, 3, 3, 4)),)
        )
        return composer.compose(
            "execution-c2",
            request,
            placement_authority=_support_placement_authority(request),
        ).work

    assert compose(DEV_HOST_CONTACT).support_reason_code == "support_insufficient_host_contact"
    # Enough contact: support is ready, and only the missing test route stops it.
    assert compose(0.1).support_reason_code == "editor_route_unavailable"
    assert compose(None).support_reason_code == "placement_host_contact_unconfigured"


def test_host_that_sam_cannot_find_routes_to_review() -> None:
    executor = SamExecutor(())
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, executor)
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.edit_request is None


def test_configured_host_match_iou_decides_which_kept_object_is_the_host() -> None:
    case = _two_keep_case()
    # The anchor box overlaps the kept table box with IoU 0.909: a host at 0.9 only.
    reply = _two_keep_reply(
        anchor=table_anchor(box=[0, 450, 1000, 950]), new_boxes=[[400, 480, 500, 580]]
    )
    assert codes_for(*case, reply) == ()
    strict = replace(LIMITS, host_match_min_iou=0.95)
    assert codes_for(*case, reply, limits=strict) == (PlacementCode.TOUCHES_PROTECTED.value,)


EXAMPLE_PROFILE = "configs/external-qwen.example.yaml"
CORRECTION_PROFILE = "configs/services/correction.example.yaml"


def _example_payload(path: str = EXAMPLE_PROFILE) -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def _raw(relative: str) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load((ROOT / relative).read_text(encoding="utf-8")))


def _write_profile(root: Path, relative: str, payload: dict[str, Any]) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return relative
