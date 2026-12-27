"""C2: placement of an object that a requirement adds (user decisions 123 and 124b).

Every Qwen reply here is scripted by ``ScriptedTransport``, a labeled test double, and
every SAM answer by the labeled ``SamExecutor`` double from the support-assembly tests.
No model, SAM worker or editor runs; nothing here is live evidence.

The tests of the removed English placement and count grammar left with it (decisions 576, 591);
the count comes from the reply's reading, the relation and anchor from the planner's checked
fields. The ``placement_planning`` profile tests are in ``test_placement_profiles``.
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import fields as dataclass_fields
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.support_assembly as assembly_module
from image_correction.add_counts import CountForm, CountReading, PromptCountVerdict
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    PlacementPlanData,
    Recommendation,
    RegionKind,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
)
from image_correction.automatic_placement import (
    REASON_PROTECTED_OVERLAP,
    AutomaticPlacementError,
    check_selection,
)
from image_correction.config import (
    AutomaticAddSettings,
    PostEditVerificationSettings,
    PostEditVerifier,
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
from image_correction.language_fields import attach_language_record
from image_correction.masking import validate_mask_png
from image_correction.observation_audit import (
    MAX_ADDED_INSTANCES,
    MAX_SCENE_OBJECTS,
    PLACEMENT_REVISION,
    AnchorObservation,
    EditProposal,
    ObservationVerdict,
    PlacementAnchor,
    PlacementCode,
    PlacementDecision,
    PlacementGroup,
    PlacementLimits,
    PlacementOutcome,
    PlacementPlan,
    PlacementSession,
    _relation_holds,
    assemble_audit_plan,
    edit_schema,
    finalize_placements,
    location_phrase,
    parse_placement_reply,
    placement_groups,
    placement_proposal_groups,
    placement_schema,
    relation_hosts,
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
    CoverageVerdict,
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    decode_planner_reply,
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
    change_kinds: dict[int, str] | None = None,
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
    if change_kinds is not None:
        for index, change_kind in change_kinds.items():
            entries[index]["change_kind"] = change_kind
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


def cat_ledger(*, stated: bool = False, tagged: bool = False) -> RequirementLedger:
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
        change_kinds=(
            {0: "object_add", 1: "background", 2: "object_add", 3: "object_remove"}
            if tagged
            else None
        ),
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
    assert PLACEMENT_REVISION == "PLACEMENT_REFINE_V12"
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
        trusted_requirement_ledger=cat_ledger(tagged=True),
    )


def _scripted_cat_calls(target: str = "cat") -> list[str]:
    tagged = cat_ledger(tagged=True)
    cat_id = tagged.requirements[2].id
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
            "target_requirement_id": cat_id,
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
    tagged = cat_ledger(tagged=True)
    bench_id = tagged.requirements[0].id
    observed = json.loads(_scripted_cat_calls()[0])
    observed["r0"].update(evidence="No bench.", answer="no - missing")
    proposed = json.loads(_scripted_cat_calls()[1])
    proposed["r0"] = {
        "requirement": "a bench",
        "instruction": "Add a park bench.",
        "action": "add_missing_object",
        "target": "bench",
        "target_requirement_id": bench_id,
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
            source_selector_box_margin_fraction=0.1,
            source_selector_min_mask_inside_fraction=0.85,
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
        host_contact_base_fraction=1.0,
    )


def test_hosted_addition_still_refuses_without_exact_placement_authority() -> None:
    request = _frozen_support_request(ON_TABLE, MaskTransport.NATIVE_MASK, (_mask((0, 4, 8, 8)),))
    work = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        min_host_contact_fraction=DEV_HOST_CONTACT,
        host_contact_base_fraction=1.0,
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
        host_contact_base_fraction=1.0,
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
            host_contact_base_fraction=None,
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
    return cast(
        dict[str, Any], load_runtime_settings(path, ROOT).settings.model_dump(mode="python")
    )


def _raw(relative: str) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load((ROOT / relative).read_text(encoding="utf-8")))


def _write_profile(root: Path, relative: str, payload: dict[str, Any]) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return relative


def _v6_edit_ledger(
    prompt: str,
    rows: list[dict[str, Any]],
    *,
    non_visual: Sequence[dict[str, Any]] = (),
    stage_count_review: bool = True,
    edit_instruction: bool = True,
) -> RequirementLedger:
    """Build a trusted v6 edit- or generation-job ledger via the real planner decoder."""
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    normalized_rows = [
        {"negative_target": "none", **item}
        if item["kind"] not in {"entity", "global"} and "negative_target" not in item
        else item
        for item in rows
    ]
    payload = decode_planner_reply(
        {
            "contract_version": "6",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "non_visual": list(non_visual),
            "source_selectors": [],
            "requirements": normalized_rows,
        },
        "v16",
    )
    analysis = analyse_planner_reply(original, payload, edit_instruction=edit_instruction)
    source_spans = tuple(
        None if item.start is None or item.end is None else (item.start, item.end)
        for item in analysis.detail.items
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=edit_instruction,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        order_verdicts=None,
        analysis=analysis,
        stage_count_review=stage_count_review,
    )
    return attach_language_record(
        ledger, payload, original, max_quote_characters=64, source_spans=source_spans
    )


def _v5_edit_ledger(
    prompt: str,
    rows: list[dict[str, Any]],
    *,
    stage_count_review: bool = True,
    edit_instruction: bool = True,
    with_language_fields: bool = True,
) -> RequirementLedger:
    """Build a trusted v5 edit- or generation-job ledger via the real v15 planner decoder."""
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    normalized_rows = [
        {"negative_target": "none", **item}
        if item["kind"] not in {"entity", "global"} and "negative_target" not in item
        else item
        for item in rows
    ]
    payload = decode_planner_reply(
        {
            "contract_version": "5",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "source_selectors": [],
            "requirements": normalized_rows,
        },
        "v15",
    )
    analysis = analyse_planner_reply(original, payload, edit_instruction=edit_instruction)
    ledger = ledger_from_planner_payload(
        edit_instruction=edit_instruction,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        order_verdicts=None,
        analysis=analysis,
        stage_count_review=stage_count_review,
    )
    if not with_language_fields:
        return ledger
    return attach_language_record(ledger, payload, original, max_quote_characters=64)


def _auto_add_settings() -> AutomaticAddSettings:
    return AutomaticAddSettings(
        enabled=True,
        min_area_fraction=LIMITS.min_box_area_fraction,
        max_area_fraction=LIMITS.max_box_area_fraction,
        min_aspect=0.25,
        max_aspect=4.0,
        ordinal_requests=True,
        multi_kind_mode="one_pass",
        review_page_enabled=True,
        review_page_name="add-review.html",
        placement_mode="boxes",
        placement_fallback="primary_only",
        placement_mode_by_route={},
        editor_placed=None,
        post_edit_verification=PostEditVerificationSettings(
            pass_policy="independent",
            verifiers=(PostEditVerifier(provider_id="claude", model_id="claude-haiku-5-5"),),
            not_applicable_kinds=("global",),
        ),
    )


def _cnt01_r5_ledger(*, with_bowl: bool = False) -> tuple[str, RequirementLedger]:
    prompt = (
        "Add three more oranges to the plate beside the wooden bowl."
        if with_bowl
        else "Add three more oranges to the plate."
    )
    rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three more ",
            "right_context": " to the plate",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "to the ",
            "right_context": " beside the" if with_bowl else ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three more oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " to the plate",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": " beside the" if with_bowl else ".",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
    ]
    nv: list[dict[str, Any]] = [
        {"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}
    ]
    if with_bowl:
        rows.append(
            {
                "segment": 0,
                "excerpt": "wooden bowl",
                "kind": "entity",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "beside the ",
                "right_context": ".",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            }
        )
        nv.append(
            {
                "segment": 0,
                "excerpt": "beside the",
                "left_context": "plate ",
                "right_context": " wooden",
            }
        )
    return prompt, _v6_edit_ledger(prompt, rows, non_visual=nv)


def _cnt01_count_verdict(ledger: RequirementLedger) -> PromptCountVerdict:
    claim = ledger.bound_edit_counts[0]
    return PromptCountVerdict(
        ledger.original_prompt_sha256,
        claim.target_ids,
        claim.basis,
        "single",
        claim.value,
        None,
        claim.quantity_span,
        claim.noun_span,
    )


def test_recorded_cnt01_r5_satisfied_relation_and_subject_exempt_host_not_oranges() -> None:
    """Regression on recorded lr779-edit-cnt-01-r5 (F1 host binding + F2 keep partition + F3 scale).

    When ``r1`` ("oranges") and ``r2`` ("to the plate") are observed SATISFIED and only ``r0``
    ("three more oranges") is VIOLATED, the group must bind anchor ``on`` -> ``plate`` (F1) and
    exclude ``r1`` and ``r2`` from ``keep_indices`` (F2) so existing oranges are governed by
    ``max_occlusion_fraction`` in ``occludables``, never zero-overlap ``protected``.
    """
    prompt, ledger = _cnt01_r5_ledger()
    texts = [item.text for item in ledger.requirements]
    assert texts == ["three more oranges", "oranges", "to the plate", "plate"]
    verdicts_tuple = verdicts(WRONG, SAT, SAT, SAT)
    proposals = {0: add("oranges", "Add three more oranges on the white plate.")}
    limits = replace(LIMITS, max_occlusion_fraction=0.2, ordinal_requests=True, automatic=True)
    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_tuple,
        proposals=proposals,
        policy=approved(placement_approval="review_required"),
        limits=limits,
    )
    assert not plan.failures and len(plan.groups) == 1
    (group,) = plan.groups
    assert (group.relation, group.anchor_name) == ("on", "plate")
    assert group.keep_indices == (3,) and group.visible_keep_indices == (3,)
    schema = placement_schema(ledger, group, limits)
    assert "anchor" in schema["required"]
    assert schema["properties"]["anchor"]["properties"]["keep_item"]["enum"] == ["none", "k0"]
    assert (
        schema["properties"]["keep"]["properties"]["k0"]["properties"]["item"]["const"] == "plate"
    )

    # Exact recorded r5 boxes (0..1000 grid, 1536x1024 source): no longer TOUCHES_PROTECTED.
    plate = [107, 479, 882, 933]
    existing_oranges = [[221, 356, 531, 811], [492, 271, 771, 705]]
    r5_new_boxes = [[677, 703, 775, 850], [560, 742, 651, 880], [781, 547, 859, 706]]
    r5_reply = {
        "object": "oranges",
        "count_form": "delta",
        "count_value": 3,
        "count_span": "Add three more oranges",
        "existing_boxes": existing_oranges,
        "visible_count": 2,
        "anchor": {"name": "plate", "relation": "on", "keep_item": "k0", "box": plate},
        "keep": {"k0": {"item": "plate", "boxes": [plate]}},
        "scene_objects": [{"name": "white plate", "box": plate}],
        "new_boxes": r5_new_boxes,
        "status": "proposed",
    }
    count_verdicts = (_cnt01_count_verdict(ledger),)
    r5_decision = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, r5_reply),
        limits,
        original_prompt=prompt,
        count_verdicts=count_verdicts,
    )
    # F3: shrunk r5 boxes (0.0124-0.0144) pass protected/relation/occlusion and stop at scale.
    assert r5_decision.code is PlacementCode.SCALE_IMPLAUSIBLE

    # Same-scale rim-straddling boxes pass every placement check, plan validation, and G02 check.
    same_scale_boxes: tuple[tuple[int, int, int, int], ...] = (
        (20, 500, 210, 740),
        (780, 550, 970, 790),
        (700, 280, 880, 540),
    )
    passing_reply = {**r5_reply, "new_boxes": [list(box) for box in same_scale_boxes]}
    passing = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, passing_reply),
        limits,
        original_prompt=prompt,
        count_verdicts=count_verdicts,
    )
    assert passing.code is None and passing.protected == ()
    outcome = finalize_placements(plan, (passing,), limits, original_prompt=prompt)
    assert outcome.review_reason_codes() == ()
    assembled = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts_tuple,
        proposals=proposals,
        placements=outcome,
        original_prompt=prompt,
        count_verdicts=count_verdicts,
    )
    validated = PlacementPlanData.validate_payload(
        assembled,
        context=AuditPlanValidationContext(
            original_prompt=prompt, policy=approved(placement_approval="review_required")
        ),
    )
    assert [r.id for r in validated.regions] == [
        "region_host_0",
        "region_place_0_0",
        "region_place_0_1",
        "region_place_0_2",
    ]
    assert all(r.parent_region_id == "region_host_0" for r in validated.regions[1:])
    check_selection(
        same_scale_boxes,
        expected_count=3,
        width=1536,
        height=1024,
        limits=_auto_add_settings(),
        protected_boxes=passing.protected,
        plan_region_boxes=same_scale_boxes,
    )

    # Unrelated kept objects stay in zero-overlap protected while existing oranges stay occludable.
    bowl_prompt, bowl_ledger = _cnt01_r5_ledger(with_bowl=True)
    bowl_verdicts = verdicts(WRONG, SAT, SAT, SAT, SAT)
    bowl_plan = placement_proposal_groups(
        ledger=bowl_ledger,
        verdicts=bowl_verdicts,
        proposals=proposals,
        policy=approved(placement_approval="review_required"),
        limits=limits,
    )
    (bowl_group,) = bowl_plan.groups
    assert bowl_group.keep_indices == (3, 4) and bowl_group.visible_keep_indices == (3, 4)
    bowl = [0, 0, 200, 200]
    bowl_keep = {
        "k0": {"item": "plate", "boxes": [plate]},
        "k1": {"item": "wooden bowl", "boxes": [bowl]},
    }
    # Grazing existing_oranges[1] (745..771, 695..705, 0.215%) passes 0.2 and fails 0.001.
    graze_boxes = [[745, 695, 945, 930], [20, 500, 210, 740], [700, 280, 880, 540]]
    graze_reply = {**r5_reply, "keep": bowl_keep, "new_boxes": graze_boxes}
    bowl_counts = (_cnt01_count_verdict(bowl_ledger),)
    graze_ok = validate_placement(
        bowl_ledger,
        bowl_group,
        parse_placement_reply(bowl_ledger, bowl_group, limits, graze_reply),
        limits,
        original_prompt=bowl_prompt,
        count_verdicts=bowl_counts,
    )
    assert graze_ok.code is None and graze_ok.protected == ((0.0, 0.0, 0.2, 0.2),)
    tight_occ = replace(limits, max_occlusion_fraction=0.001)
    assert (
        validate_placement(
            bowl_ledger,
            bowl_group,
            parse_placement_reply(bowl_ledger, bowl_group, tight_occ, graze_reply),
            tight_occ,
            original_prompt=bowl_prompt,
            count_verdicts=bowl_counts,
        ).code
        is PlacementCode.OCCLUSION_EXCEEDED
    )
    # Touching the unrelated wooden bowl still fails TOUCHES_PROTECTED and REASON_PROTECTED_OVERLAP.
    touch_bowl: tuple[tuple[int, int, int, int], ...] = (
        (20, 150, 210, 600),
        (780, 550, 970, 790),
        (700, 280, 880, 540),
    )
    touch_reply = {**r5_reply, "keep": bowl_keep, "new_boxes": [list(box) for box in touch_bowl]}
    touch_dec = validate_placement(
        bowl_ledger,
        bowl_group,
        parse_placement_reply(bowl_ledger, bowl_group, limits, touch_reply),
        limits,
        original_prompt=bowl_prompt,
        count_verdicts=bowl_counts,
    )
    assert touch_dec.code is PlacementCode.TOUCHES_PROTECTED
    with pytest.raises(AutomaticPlacementError) as exc_info:
        check_selection(
            touch_bowl,
            expected_count=3,
            width=1536,
            height=1024,
            limits=_auto_add_settings(),
            protected_boxes=((0.0, 0.0, 0.2, 0.2),),
            plan_region_boxes=touch_bowl,
        )
    assert exc_info.value.reason_code == REASON_PROTECTED_OVERLAP


def test_placement_grouping_bug_class_sweep() -> None:
    """Bind satisfied subject relations and exclude subject rows from keep."""
    limits = replace(LIMITS, ordinal_requests=True, automatic=True)
    policy = approved(placement_approval="review_required")

    # 1. Satisfied entity/relation with violated attribute: binds host & excludes subject.
    obj_prompt = "Add a small potted plant on the windowsill."
    obj_ledger = _v6_edit_ledger(
        obj_prompt,
        [
            {
                "segment": 0,
                "excerpt": "potted plant",
                "kind": "entity",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "small ",
                "right_context": " on the",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "small",
                "kind": "attribute",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "a ",
                "right_context": " potted plant",
                "depends_on": [0],
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "windowsill",
                "kind": "entity",
                "atomic": True,
                "change_kind": "layout",
                "role": "final",
                "left_context": "on the ",
                "right_context": ".",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "on the windowsill",
                "kind": "relation",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "plant ",
                "right_context": ".",
                "depends_on": [0, 2],
                "relation_type": "on",
                "relation_anchor": 2,
                "polarity": "affirmative",
            },
        ],
        stage_count_review=False,
    )
    # Order by start offset: small (0), potted plant (1), on the windowsill (2), windowsill (3).
    assert [r.text for r in obj_ledger.requirements] == [
        "small",
        "potted plant",
        "on the windowsill",
        "windowsill",
    ]
    obj_plan = placement_proposal_groups(
        ledger=obj_ledger,
        verdicts=verdicts(WRONG, SAT, SAT, SAT),
        proposals={0: add("potted plant")},
        policy=policy,
        limits=limits,
    )
    (obj_group,) = obj_plan.groups
    assert (obj_group.relation, obj_group.anchor_name) == ("on", "windowsill")
    assert obj_group.keep_indices == (3,) and obj_group.visible_keep_indices == (3,)

    # 2. Satisfied relation + VIOLATED/VISIBLE host in add_indices: relation_hosts exempts host.
    _, cnt_ledger = _cnt01_r5_ledger()
    host_verdicts = verdicts(WRONG, SAT, SAT, WRONG)
    host_proposals = {0: add("oranges"), 3: add("plate")}
    hosts = relation_hosts(cnt_ledger, host_verdicts, [0, 3])
    assert hosts == {3: (0,)}
    host_plan = placement_proposal_groups(
        ledger=cnt_ledger,
        verdicts=host_verdicts,
        proposals=host_proposals,
        policy=policy,
        limits=limits,
    )
    assert not host_plan.failures and len(host_plan.groups) == 1
    assert host_plan.groups[0].keep_indices == (3,)
    outcome = PlacementOutcome(
        decisions=(
            PlacementDecision(
                group=host_plan.groups[0],
                code=None,
                anchor=PlacementAnchor("plate", "on", (0.107, 0.479, 0.882, 0.933)),
                new_boxes=(
                    (0.02, 0.5, 0.21, 0.74),
                    (0.78, 0.55, 0.97, 0.79),
                    (0.70, 0.28, 0.88, 0.54),
                ),
                reading=CountReading(CountForm.DELTA, 3, "Add three more oranges"),
            ),
        )
    )
    assembled = assemble_audit_plan(
        ledger=cnt_ledger,
        verdicts=host_verdicts,
        proposals=host_proposals,
        placements=outcome,
        original_prompt="Add three more oranges to the plate.",
        count_verdicts=(_cnt01_count_verdict(cnt_ledger),),
    )
    assert assembled["recommendation"] == "edit"
    assert assembled["requirements"][3]["status"] == "satisfied"

    # 3. Negative targets stay forbidden and keep unrelated items protected without hijacking.
    neg_prompt = "Add three oranges, no tablecloth, keep the wooden bowl."
    neg_ledger = _v6_edit_ledger(
        neg_prompt,
        [
            {
                "segment": 0,
                "excerpt": "oranges",
                "kind": "entity",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "three ",
                "right_context": ", no",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "three oranges",
                "kind": "count",
                "atomic": True,
                "change_kind": "count",
                "role": "final",
                "left_context": "Add ",
                "right_context": ", no",
                "depends_on": [0],
                "count_basis": "added",
                "count_value": 3,
                "count_unit": "single",
                "count_quote": "three",
                "count_noun_quote": "oranges",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "tablecloth",
                "kind": "entity",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "no ",
                "right_context": ", keep",
                "plain_noun_phrase": True,
                "polarity": "negative",
            },
            {
                "segment": 0,
                "excerpt": "no tablecloth",
                "kind": "negative",
                "atomic": True,
                "change_kind": "attribute",
                "role": "negative",
                "left_context": ", ",
                "right_context": ", keep",
                "depends_on": [2],
                "negative_target": 2,
                "requested_edit": False,
                "negation_quote": "no tablecloth",
                "polarity": "negative",
            },
            {
                "segment": 0,
                "excerpt": "wooden bowl",
                "kind": "entity",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "keep the ",
                "right_context": ".",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        ],
        non_visual=[
            {"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"},
            {
                "segment": 0,
                "excerpt": "keep the",
                "left_context": ", ",
                "right_context": " wooden bowl",
            },
        ],
    )
    neg_by_text = {row.text: idx for idx, row in enumerate(neg_ledger.requirements)}
    neg_verdicts = verdicts(WRONG, SAT, ABSENT, SAT, SAT)
    neg_plan = placement_proposal_groups(
        ledger=neg_ledger,
        verdicts=neg_verdicts,
        proposals={neg_by_text["three oranges"]: add("oranges")},
        policy=policy,
        limits=limits,
    )
    (neg_group,) = neg_plan.groups
    assert neg_group.relation is None and neg_group.anchor_name is None
    assert neg_group.keep_indices == (neg_by_text["wooden bowl"],)
    assert neg_group.forbidden_indices == (neg_by_text["no tablecloth"],)

    # 4. Inverse-anchor ("cherry on the oranges"): oranges stays anchorless; cherry binds oranges.
    inv_prompt = "Add three oranges, a cherry on the oranges."
    inv_ledger = _v6_edit_ledger(
        inv_prompt,
        [
            {
                "segment": 0,
                "excerpt": "oranges",
                "kind": "entity",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "three ",
                "right_context": ", a",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "three oranges",
                "kind": "count",
                "atomic": True,
                "change_kind": "count",
                "role": "final",
                "left_context": "Add ",
                "right_context": ", a",
                "depends_on": [0],
                "count_basis": "added",
                "count_value": 3,
                "count_unit": "single",
                "count_quote": "three",
                "count_noun_quote": "oranges",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "cherry",
                "kind": "entity",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": ", a ",
                "right_context": " on",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "on the oranges",
                "kind": "relation",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "cherry ",
                "right_context": ".",
                "depends_on": [2, 0],
                "relation_type": "on",
                "relation_anchor": 0,
                "polarity": "affirmative",
            },
        ],
        non_visual=[
            {"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}
        ],
    )
    inv_by_text = {row.text: idx for idx, row in enumerate(inv_ledger.requirements)}
    inv_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i == inv_by_text["three oranges"]
            else (
                RequirementStatus.VIOLATED
                if i == inv_by_text["cherry"]
                else RequirementStatus.SATISFIED
            ),
            ObservationType.NOT_OBSERVED if i == inv_by_text["cherry"] else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(inv_ledger.requirements))
    )
    inv_plan = placement_proposal_groups(
        ledger=inv_ledger,
        verdicts=inv_verdicts,
        proposals={
            inv_by_text["three oranges"]: add("oranges"),
            inv_by_text["cherry"]: add("cherry"),
        },
        policy=policy,
        limits=limits,
    )
    by_target = {g.target: g for g in inv_plan.groups}
    assert by_target["oranges"].relation is None
    assert (by_target["cherry"].relation, by_target["cherry"].anchor_name) == ("on", "oranges")

    # 5. Satisfied relation with missing/unsupported reading fails closed.
    no_reading = cnt_ledger.model_copy(update={"language_fields": None})
    unest = placement_proposal_groups(
        ledger=no_reading,
        verdicts=verdicts(WRONG, SAT, SAT, SAT),
        proposals={0: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not unest.groups and unest.failures == {0: PlacementCode.RELATION_UNESTABLISHED}

    assert cnt_ledger.language_fields is not None
    other_items = tuple(
        item.model_copy(update={"relation": item.relation.model_copy(update={"relation": "other"})})
        if item.relation is not None
        else item
        for item in cnt_ledger.language_fields.items
    )
    unsupported_ledger = cnt_ledger.model_copy(
        update={
            "language_fields": cnt_ledger.language_fields.model_copy(update={"items": other_items})
        }
    )
    unsup = placement_proposal_groups(
        ledger=unsupported_ledger,
        verdicts=verdicts(WRONG, SAT, SAT, SAT),
        proposals={0: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not unsup.groups and unsup.failures == {0: PlacementCode.RELATION_UNSUPPORTED}

    # 6. Satisfied EVENT ("Add") and ATTRIBUTE ("red") attached to subject stay out of keep.
    mod_prompt = "Add three red oranges to the plate."
    mod_ledger = _v6_edit_ledger(
        mod_prompt,
        [
            {
                "segment": 0,
                "excerpt": "oranges",
                "kind": "entity",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "red ",
                "right_context": " to",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "Add",
                "kind": "event",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "",
                "right_context": " three",
                "depends_on": [0],
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "red",
                "kind": "attribute",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "three ",
                "right_context": " oranges",
                "depends_on": [0],
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "three red oranges",
                "kind": "count",
                "atomic": True,
                "change_kind": "count",
                "role": "final",
                "left_context": "Add ",
                "right_context": " to the plate",
                "depends_on": [0],
                "count_basis": "added",
                "count_value": 3,
                "count_unit": "single",
                "count_quote": "three",
                "count_noun_quote": "oranges",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "plate",
                "kind": "entity",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "to the ",
                "right_context": ".",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "to the plate",
                "kind": "relation",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "oranges ",
                "right_context": ".",
                "depends_on": [0, 4],
                "relation_type": "on",
                "relation_anchor": 4,
                "polarity": "affirmative",
            },
        ],
    )
    # Offsets: Add (0), three red oranges (1), red (2), oranges (3), to the plate (4), plate (5).
    mod_count_idx = next(
        i for i, r in enumerate(mod_ledger.requirements) if r.text == "three red oranges"
    )
    mod_plate_idx = next(i for i, r in enumerate(mod_ledger.requirements) if r.text == "plate")
    mod_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == mod_count_idx else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Seen.",
        )
        for i in range(len(mod_ledger.requirements))
    )
    mod_plan = placement_proposal_groups(
        ledger=mod_ledger,
        verdicts=mod_verdicts,
        proposals={mod_count_idx: add("oranges")},
        policy=policy,
        limits=limits,
    )
    (mod_group,) = mod_plan.groups
    assert mod_group.keep_indices == (mod_plate_idx,)
    assert mod_group.visible_keep_indices == (mod_plate_idx,)


def _probe_1b_retained_dependent_ledger() -> tuple[str, RequirementLedger]:
    prompt = "Add an umbrella held by the woman on the bench."
    rows = [
        {
            "segment": 0,
            "excerpt": "umbrella",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " held",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "held by the woman",
            "kind": "event",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "umbrella ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "the woman",
            "kind": "entity",
            "atomic": True,
            "change_kind": "pose",
            "role": "retained",
            "left_context": "held by ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "bench",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "retained",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the bench",
            "kind": "relation",
            "atomic": True,
            "change_kind": "pose",
            "role": "final",
            "left_context": "the woman ",
            "right_context": ".",
            "depends_on": [2, 3],
            "relation_type": "on",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
    ]
    nv = [{"segment": 0, "excerpt": "Add an", "left_context": "", "right_context": " umbrella"}]
    return prompt, _v6_edit_ledger(prompt, rows, non_visual=nv, stage_count_review=False)


def test_probe_1b_retained_entity_in_event_depends_on_stays_protected() -> None:
    """Probe 1B (F1): retained POSE entity in EVENT.depends_on stays protected and non-host."""
    prompt, ledger = _probe_1b_retained_dependent_ledger()
    by_text = {row.text: idx for idx, row in enumerate(ledger.requirements)}
    verdicts_tuple = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {by_text["umbrella"], by_text["held by the woman"]}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED
            if i in {by_text["umbrella"], by_text["held by the woman"]}
            else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    proposals = {
        by_text["umbrella"]: add("umbrella"),
        by_text["held by the woman"]: add("umbrella"),
    }
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_tuple,
        proposals=proposals,
        policy=approved(placement_approval="review_required"),
        limits=limits,
    )
    assert not plan.failures and len(plan.groups) == 1
    (group,) = plan.groups
    assert group.relation is None and group.anchor_name is None and group.anchor_id is None
    assert by_text["the woman"] in group.keep_indices
    assert by_text["the woman"] in group.visible_keep_indices
    assert by_text["bench"] in group.keep_indices
    assert by_text["bench"] in group.visible_keep_indices

    woman_box = [400, 350, 600, 750]
    bench_box = [100, 500, 900, 950]
    keep_payload = {
        f"k{pos}": {
            "item": ledger.requirements[idx].text,
            "boxes": (
                [woman_box]
                if idx == by_text["the woman"]
                else ([bench_box] if idx == by_text["bench"] else [])
            ),
        }
        for pos, idx in enumerate(group.keep_indices)
    }
    overlap_reply = {
        "object": "umbrella",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "an umbrella",
        "existing_boxes": [],
        "visible_count": 0,
        "keep": keep_payload,
        "scene_objects": [],
        "new_boxes": [[420, 360, 580, 600]],
        "status": "proposed",
    }
    decision = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, overlap_reply),
        limits,
        original_prompt=prompt,
    )
    assert decision.code is PlacementCode.TOUCHES_PROTECTED

    clear_reply = {**overlap_reply, "new_boxes": [[50, 50, 220, 220]]}
    accepted = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, clear_reply),
        limits,
        original_prompt=prompt,
    )
    assert accepted.code is None
    norm_woman = tuple(v / 1000.0 for v in woman_box)
    norm_bench = tuple(v / 1000.0 for v in bench_box)
    assert norm_woman in accepted.protected and norm_bench in accepted.protected
    with pytest.raises(AutomaticPlacementError) as exc_info:
        check_selection(
            ((420, 360, 580, 600),),
            expected_count=1,
            width=1000,
            height=1000,
            limits=_auto_add_settings(),
            protected_boxes=accepted.protected,
            plan_region_boxes=((420, 360, 580, 600),),
        )
    assert exc_info.value.reason_code == REASON_PROTECTED_OVERLAP


def test_probe_1c_negated_relation_never_binds_host_or_exempts_anchor() -> None:
    """Probe 1C (F2): negated RELATION rows are never bound as positive hosts in any form."""
    prompt = "Add three oranges, not on the tablecloth."
    rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "not on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "not on the tablecloth",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": ".",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "not on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "oranges, ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "negation_quote": "not",
            "polarity": "negative",
        },
    ]
    nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}]
    ledger = _v6_edit_ledger(prompt, rows, non_visual=nv)
    by_text_kind = {(r.text, r.kind): idx for idx, r in enumerate(ledger.requirements)}
    count_idx = by_text_kind[("three oranges", RequirementKind.COUNT)]
    rel_idx = by_text_kind[("not on the tablecloth", RequirementKind.RELATION)]
    neg_idx = by_text_kind[("not on the tablecloth", RequirementKind.NEGATIVE)]
    cloth_idx = by_text_kind[("tablecloth", RequirementKind.ENTITY)]

    assert ledger.requirements[rel_idx].id not in ledger.negative_carrier_ids()
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    policy = approved(placement_approval="review_required")
    verdicts_tuple = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == count_idx else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == count_idx else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    # Even if relation_hosts sees both count_idx and cloth_idx in add_indices, negated rel skips it.
    assert relation_hosts(ledger, verdicts_tuple, [count_idx, rel_idx, cloth_idx]) == {}

    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_tuple,
        proposals={count_idx: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not plan.failures and len(plan.groups) == 1
    (group,) = plan.groups
    assert group.relation is None and group.anchor_name is None and group.anchor_id is None
    assert cloth_idx in group.keep_indices and cloth_idx in group.visible_keep_indices
    assert group.forbidden_indices == (neg_idx,)

    # Same protection holds even if language_fields is absent (falls back to NEGATIVE span scope).
    no_lf_plan = placement_proposal_groups(
        ledger=ledger.model_copy(update={"language_fields": None}),
        verdicts=verdicts_tuple,
        proposals={count_idx: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not no_lf_plan.failures and no_lf_plan.groups[0].relation is None

    # If the negated relation itself is proposed as add_missing_object, _bind_group refuses it.
    neg_proposed = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_tuple,
        proposals={count_idx: add("oranges"), rel_idx: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not neg_proposed.groups
    assert set(neg_proposed.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}

    # Paired with a positive host relation ("to the plate"), only the positive host binds.
    paired_prompt = "Add three oranges to the plate, not on the tablecloth."
    paired_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": " to the plate",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " to the plate",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "to the ",
            "right_context": ", not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ", not",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "not on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "not on the tablecloth",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "plate, ",
            "right_context": ".",
            "depends_on": [0, 4],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "not on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "plate, ",
            "right_context": ".",
            "depends_on": [0, 4],
            "relation_type": "on",
            "relation_anchor": 4,
            "negation_quote": "not",
            "polarity": "negative",
        },
    ]
    paired_ledger = _v6_edit_ledger(paired_prompt, paired_rows, non_visual=nv)
    paired_count = next(
        i for i, r in enumerate(paired_ledger.requirements) if r.text == "three oranges"
    )
    paired_cloth = next(
        i for i, r in enumerate(paired_ledger.requirements) if r.text == "tablecloth"
    )
    paired_plate = next(i for i, r in enumerate(paired_ledger.requirements) if r.text == "plate")
    paired_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == paired_count else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == paired_count else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(paired_ledger.requirements))
    )
    paired_plan = placement_proposal_groups(
        ledger=paired_ledger,
        verdicts=paired_verdicts,
        proposals={paired_count: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not paired_plan.failures and len(paired_plan.groups) == 1
    assert (paired_plan.groups[0].relation, paired_plan.groups[0].anchor_name) == ("on", "plate")
    assert paired_plan.groups[0].anchor_id == paired_ledger.requirements[paired_plate].id
    assert paired_cloth in paired_plan.groups[0].keep_indices


def test_probe_1d_sibling_object_add_and_duplicate_text_host_id() -> None:
    """Probes 1D-i & 1D-ii (F1 + F3): sibling OBJECT_ADD stays protected; host matches by ID."""
    # Probe 1D-i: satisfied sibling OBJECT_ADD ("candle") in RELATION.depends_on stays protected.
    sib_prompt = "Add a candle, and add an orange on the plate beside the candle."
    sib_rows = [
        {
            "segment": 0,
            "excerpt": "candle",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "a ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": " beside",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate beside the candle",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [1, 2, 0],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    sib_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " candle"},
        {
            "segment": 0,
            "excerpt": ", and add an",
            "left_context": "candle",
            "right_context": " orange",
        },
    ]
    sib_ledger = _v6_edit_ledger(sib_prompt, sib_rows, non_visual=sib_nv, stage_count_review=False)
    candle_idx = next(i for i, r in enumerate(sib_ledger.requirements) if r.text == "candle")
    orange_idx = next(i for i, r in enumerate(sib_ledger.requirements) if r.text == "orange")
    plate_idx = next(i for i, r in enumerate(sib_ledger.requirements) if r.text == "plate")
    rel_idx = next(
        i for i, r in enumerate(sib_ledger.requirements) if r.kind is RequirementKind.RELATION
    )
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    policy = approved(placement_approval="review_required")
    sib_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {orange_idx, rel_idx}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in {orange_idx, rel_idx} else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(sib_ledger.requirements))
    )
    sib_plan = placement_proposal_groups(
        ledger=sib_ledger,
        verdicts=sib_verdicts,
        proposals={orange_idx: add("orange"), rel_idx: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not sib_plan.failures and len(sib_plan.groups) == 1
    (sib_group,) = sib_plan.groups
    assert candle_idx in sib_group.keep_indices and candle_idx in sib_group.visible_keep_indices
    assert (sib_group.relation, sib_group.anchor_name) == ("on", "plate")
    assert sib_group.anchor_id == sib_ledger.requirements[plate_idx].id

    # Two distinct OBJECT_ADD entities merged under one target label fail closed (TARGET_AMBIGUOUS).
    merged_entities = placement_proposal_groups(
        ledger=sib_ledger,
        verdicts=verdicts(WRONG, WRONG, SAT, SAT),
        proposals={candle_idx: add("object"), orange_idx: add("object")},
        policy=policy,
        limits=limits,
    )
    assert not merged_entities.groups
    assert PlacementCode.TARGET_AMBIGUOUS in set(merged_entities.failures.values())

    # Probe 1D-ii: two kept entities share exact text "plate"; only anchor_id may be exempted.
    dup_prompt = "Keep the plate on the left, add an orange to the plate on the right."
    dup_rows = [
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "retained",
            "left_context": "Keep the ",
            "right_context": " on the left",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " to the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "retained",
            "left_context": "to the ",
            "right_context": " on the right",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate on the right",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [1, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    dup_nv = [
        {"segment": 0, "excerpt": "Keep the", "left_context": "", "right_context": " plate"},
        {
            "segment": 0,
            "excerpt": "on the left, add an",
            "left_context": "plate ",
            "right_context": " orange",
        },
    ]
    dup_ledger = _v6_edit_ledger(dup_prompt, dup_rows, non_visual=dup_nv, stage_count_review=False)
    plate_indices = [i for i, r in enumerate(dup_ledger.requirements) if r.text == "plate"]
    left_plate_idx, right_plate_idx = plate_indices[0], plate_indices[1]
    dup_orange_idx = next(i for i, r in enumerate(dup_ledger.requirements) if r.text == "orange")
    dup_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == dup_orange_idx else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == dup_orange_idx else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(dup_ledger.requirements))
    )
    dup_plan = placement_proposal_groups(
        ledger=dup_ledger,
        verdicts=dup_verdicts,
        proposals={dup_orange_idx: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not dup_plan.failures and len(dup_plan.groups) == 1
    (dup_group,) = dup_plan.groups
    assert dup_group.anchor_id == dup_ledger.requirements[right_plate_idx].id
    left_pos = dup_group.keep_indices.index(left_plate_idx)
    right_pos = dup_group.keep_indices.index(right_plate_idx)
    left_box = [50, 450, 350, 850]
    right_box = [600, 450, 900, 850]
    keep_boxes = {
        f"k{pos}": {
            "item": dup_ledger.requirements[idx].text,
            "boxes": (
                [left_box]
                if idx == left_plate_idx
                else ([right_box] if idx == right_plate_idx else [])
            ),
        }
        for pos, idx in enumerate(dup_group.keep_indices)
    }
    wrong_host_reply = {
        "object": "orange",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "an orange",
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "plate", "relation": "on", "keep_item": f"k{left_pos}", "box": left_box},
        "keep": keep_boxes,
        "scene_objects": [],
        "new_boxes": [[150, 550, 250, 700]],
        "status": "proposed",
    }
    wrong_dec = validate_placement(
        dup_ledger,
        dup_group,
        parse_placement_reply(dup_ledger, dup_group, limits, wrong_host_reply),
        limits,
        original_prompt=dup_prompt,
    )
    assert wrong_dec.code is PlacementCode.TOUCHES_PROTECTED

    right_host_reply = {
        **wrong_host_reply,
        "anchor": {
            "name": "plate",
            "relation": "on",
            "keep_item": f"k{right_pos}",
            "box": right_box,
        },
        "new_boxes": [[700, 550, 800, 700]],
    }
    right_dec = validate_placement(
        dup_ledger,
        dup_group,
        parse_placement_reply(dup_ledger, dup_group, limits, right_host_reply),
        limits,
        original_prompt=dup_prompt,
    )
    assert right_dec.code is None
    assert tuple(v / 1000.0 for v in left_box) in right_dec.protected
    assert tuple(v / 1000.0 for v in right_box) not in right_dec.protected


def test_probe_1e_inverse_anchor_with_satisfied_subject_fails_closed() -> None:
    """Probe 1E (F3): inverse-anchor relation in group.indices fails closed when entity is SAT."""
    inv_prompt = "Add three oranges, a cherry on the oranges."
    inv_rows = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", a",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", a",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "cherry",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": ", a ",
            "right_context": " on",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the oranges",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "cherry ",
            "right_context": ".",
            "depends_on": [2, 0],
            "relation_type": "on",
            "relation_anchor": 0,
            "polarity": "affirmative",
        },
    ]
    inv_nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}]
    inv_ledger = _v6_edit_ledger(inv_prompt, inv_rows, non_visual=inv_nv)
    by_text = {row.text: idx for idx, row in enumerate(inv_ledger.requirements)}
    verdicts_tuple = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {by_text["three oranges"], by_text["on the oranges"]}
            else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Seen.",
        )
        for i in range(len(inv_ledger.requirements))
    )
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    plan = placement_proposal_groups(
        ledger=inv_ledger,
        verdicts=verdicts_tuple,
        proposals={
            by_text["three oranges"]: add("oranges"),
            by_text["on the oranges"]: add("oranges"),
        },
        policy=approved(placement_approval="review_required"),
        limits=limits,
    )
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}


def test_probe_1f_v6_generation_ledger_extracts_satisfied_subject_on_violated_relation() -> None:
    """Probe 1F (F1): v6 generation ledgers extract satisfied subject ENTITY when RELATION fails."""
    gen_prompt = "Generate three red oranges on the plate beside the wooden bowl."
    gen_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "red ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "three ",
            "right_context": " oranges",
            "depends_on": [0],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three red oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "Generate ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "total",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "on the ",
            "right_context": " beside",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "oranges ",
            "right_context": " beside",
            "depends_on": [0, 3],
            "relation_type": "on",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "wooden bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "beside the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
    ]
    gen_nv = [
        {"segment": 0, "excerpt": "Generate", "left_context": "", "right_context": " three"},
        {
            "segment": 0,
            "excerpt": "beside the",
            "left_context": "plate ",
            "right_context": " wooden",
        },
    ]
    gen_ledger = _v6_edit_ledger(gen_prompt, gen_rows, non_visual=gen_nv, edit_instruction=False)
    assert gen_ledger.edit_job is None
    by_text = {row.text: idx for idx, row in enumerate(gen_ledger.requirements)}
    rel_idx = by_text["on the plate"]
    plate_idx = by_text["plate"]
    bowl_idx = by_text["wooden bowl"]
    oranges_idx = by_text["oranges"]
    gen_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == rel_idx else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Seen.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    limits = replace(LIMITS, max_occlusion_fraction=0.2, automatic=True, ordinal_requests=True)
    plan = placement_proposal_groups(
        ledger=gen_ledger,
        verdicts=gen_verdicts,
        proposals={rel_idx: add("oranges")},
        policy=approved(placement_approval="review_required"),
        limits=limits,
    )
    assert not plan.failures and len(plan.groups) == 1
    (group,) = plan.groups
    assert (group.relation, group.anchor_name) == ("on", "plate")
    assert group.anchor_id == gen_ledger.requirements[plate_idx].id
    assert oranges_idx not in group.keep_indices
    assert by_text["red"] not in group.keep_indices
    assert by_text["three red oranges"] not in group.keep_indices
    assert group.keep_indices == tuple(sorted([plate_idx, bowl_idx]))


@functools.lru_cache(maxsize=2048)
def _cached_property_ledger(
    is_generation: bool,
    positive_rel_kind: str,
    with_retained_dependent: bool,
    with_sibling_add_in_rel: bool,
    negated_rel_mode: str,
    multi_subject_mode: str,
    with_duplicate_plate: bool,
    inverse_mode: str,
    unrelated_count: int,
    with_attr: bool = False,
) -> tuple[
    str,
    RequirementLedger,
    dict[str, int],
    dict[str, tuple[int, int]],
    tuple[str, ...],
    str,
    str,
]:
    """Build and cache the decoded v6 ledger for one generated graph topology."""
    has_pos_rel = positive_rel_kind != "none"
    use_ternary_pos = with_sibling_add_in_rel or multi_subject_mode in {
        "merge_ternary_into_bowl",
        "two_ternaries",
    }
    clauses: list[str] = []
    if with_duplicate_plate:
        clauses.append("Keep the left plate")
    verb = "Generate" if is_generation else "Add"
    if with_attr:
        count_phrase = "five sweet oranges" if is_generation else "three more sweet oranges"
    else:
        count_phrase = "five oranges" if is_generation else "three more oranges"
    qty_word = "five" if is_generation else "three"
    head = f"{verb} {count_phrase}"
    if with_retained_dependent:
        head += " held by the woman"
    prep = ""
    if has_pos_rel:
        prep = {
            "on": "to the plate",
            "in": "in the plate",
            "above": "above the plate",
        }[positive_rel_kind]
        head += f" {prep}"
        if use_ternary_pos:
            head += " beside the candle"
        elif multi_subject_mode == "merge_gen_two_empty_rels":
            head += f", also {prep}"
    clauses.append(head)
    if multi_subject_mode in {
        "merge_ternary_into_bowl",
        "merge_attr_into_bowl",
        "merge_gen_empty_rel",
        "merge_gen_unbound_attr",
        "merge_edit_retained_event",
        "merge_edit_retained_entity",
    }:
        clauses.append("a bowl" if is_generation else "add a bowl")
    if multi_subject_mode == "merge_gen_unbound_attr":
        clauses.append("a blue object")
    elif multi_subject_mode == "gen_two_unbound_attrs":
        clauses.append("a blue tall object")
    elif multi_subject_mode in {
        "merge_edit_retained_event",
        "edit_solo_retained_event",
        "merge_edit_retained_entity",
    }:
        clauses.append("make the woman smile")
    if use_ternary_pos or multi_subject_mode == "merge_into_oranges":
        if multi_subject_mode == "merge_into_oranges":
            candle_clause = (
                "a candle to the plate" if is_generation else "add a candle to the plate"
            )
            clauses.append(candle_clause)
        else:
            clauses.append("a candle" if is_generation else "add a candle")
    if multi_subject_mode == "two_ternaries":
        assert has_pos_rel
        clauses.append("a lime" if is_generation else "add a lime")
        clauses.append(
            f"a pear {prep} beside the lime"
            if is_generation
            else f"add a pear {prep} beside the lime"
        )
    if negated_rel_mode == "same_span":
        clauses.append("not on the tablecloth")
    elif negated_rel_mode in {"disjoint_span", "disjoint_event"}:
        clauses.append("do not place them on the tablecloth")
    elif negated_rel_mode == "disjoint_attr":
        clauses.append("do not place red ones on the tablecloth")
    if with_retained_dependent:
        clauses.append("the woman on the bench")
    if inverse_mode != "none":
        clauses.append("a cherry on the oranges")
    unrelated_names = ("wooden bowl", "utensil crock")[:unrelated_count]
    for name in unrelated_names:
        clauses.append(f"keep the {name}")
    prompt = ", ".join(clauses) + "."

    ck_add = "attribute" if is_generation else "object_add"
    ck_count = "attribute" if is_generation else "count"
    ck_attr = "attribute"
    ck_layout = "attribute" if is_generation else "layout"
    ck_pose = "attribute" if is_generation else "pose"

    rows: list[dict[str, Any]] = []
    nv: list[dict[str, Any]] = []
    idx_map: dict[str, int] = {}

    def _add_row(key: str, entry: dict[str, Any]) -> int:
        idx = len(rows)
        rows.append(entry)
        idx_map[key] = idx
        return idx

    def _span_ctx(fragment: str) -> tuple[str, str]:
        start = prompt.index(fragment)
        end = start + len(fragment)
        left = prompt[max(0, start - 16) : start]
        right = prompt[end : min(len(prompt), end + 16)]
        return left, right

    def _add_nv(fragment: str) -> None:
        left, right = _span_ctx(fragment)
        nv.append({"segment": 0, "excerpt": fragment, "left_context": left, "right_context": right})

    def _add_nv_before(fragment: str, after: str) -> None:
        pos = prompt.index(f"{fragment} {after}")
        nv.append(
            {
                "segment": 0,
                "excerpt": fragment,
                "left_context": prompt[max(0, pos - 16) : pos],
                "right_context": prompt[
                    pos + len(fragment) : min(len(prompt), pos + len(fragment) + 16)
                ],
            }
        )

    if with_duplicate_plate:
        _add_row(
            "left_plate",
            {
                "segment": 0,
                "excerpt": "plate",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_attr,
                "role": "retained",
                "left_context": "Keep the left ",
                "right_context": ", ",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        _add_nv("Keep the left")

    _add_nv(verb)
    o_start = prompt.index(count_phrase) + len(count_phrase) - len("oranges")
    o_end = o_start + len("oranges")
    o_left = "sweet " if with_attr else ("five " if is_generation else "three more ")
    oranges_idx = _add_row(
        "oranges",
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": ck_add,
            "role": "final",
            "left_context": o_left,
            "right_context": prompt[o_end : min(len(prompt), o_end + 16)],
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
    )
    if with_attr:
        _add_row(
            "attr_oranges",
            {
                "segment": 0,
                "excerpt": "sweet",
                "kind": "attribute",
                "atomic": True,
                "change_kind": ck_attr,
                "role": "final",
                "left_context": "five " if is_generation else "three more ",
                "right_context": " oranges",
                "depends_on": [oranges_idx],
                "polarity": "affirmative",
            },
        )
    c_left, c_right = _span_ctx(count_phrase)
    _add_row(
        "count_oranges",
        {
            "segment": 0,
            "excerpt": count_phrase,
            "kind": "count",
            "atomic": True,
            "change_kind": ck_count,
            "role": "final",
            "left_context": c_left,
            "right_context": c_right,
            "depends_on": [oranges_idx],
            "count_basis": "total" if is_generation else "added",
            "count_value": 5 if is_generation else 3,
            "count_unit": "single",
            "count_quote": qty_word,
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
    )
    if with_retained_dependent:
        woman_frag = "held by the woman"
        w_pos = prompt.index(woman_frag) + len("held by ")
        woman_idx = _add_row(
            "the woman",
            {
                "segment": 0,
                "excerpt": "the woman",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_pose,
                "role": "retained",
                "left_context": prompt[max(0, w_pos - 12) : w_pos],
                "right_context": prompt[w_pos + 9 : w_pos + 21],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        ev_left, ev_right = _span_ctx(woman_frag)
        _add_row(
            "held by the woman",
            {
                "segment": 0,
                "excerpt": woman_frag,
                "kind": "event",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": ev_left,
                "right_context": ev_right,
                "depends_on": [oranges_idx, woman_idx],
                "polarity": "affirmative",
            },
        )
        b_start = prompt.index("on the bench") + len("on the ")
        b_end = b_start + len("bench")
        bench_idx = _add_row(
            "bench",
            {
                "segment": 0,
                "excerpt": "bench",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_layout,
                "role": "retained",
                "left_context": "on the ",
                "right_context": prompt[b_end : min(len(prompt), b_end + 16)],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        wb_left, wb_right = _span_ctx("on the bench")
        _add_row(
            "on the bench",
            {
                "segment": 0,
                "excerpt": "on the bench",
                "kind": "relation",
                "atomic": True,
                "change_kind": ck_pose,
                "role": "final",
                "left_context": wb_left,
                "right_context": wb_right,
                "depends_on": [woman_idx, bench_idx],
                "relation_type": "on",
                "relation_anchor": bench_idx,
                "polarity": "affirmative",
            },
        )
        _add_nv(", the woman")

    if multi_subject_mode in {
        "merge_ternary_into_bowl",
        "merge_attr_into_bowl",
        "merge_gen_empty_rel",
        "merge_gen_unbound_attr",
        "merge_edit_retained_event",
        "merge_edit_retained_entity",
    }:
        bowl_prefix = ", a " if is_generation else ", add a "
        b_pos = prompt.index(f"{bowl_prefix}bowl") + len(bowl_prefix)
        _add_row(
            "bowl",
            {
                "segment": 0,
                "excerpt": "bowl",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": prompt[max(0, b_pos - 16) : b_pos],
                "right_context": prompt[b_pos + 4 : min(len(prompt), b_pos + 20)],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        if not is_generation:
            _add_nv_before(", add a", "bowl")

    if multi_subject_mode in {"merge_gen_unbound_attr", "gen_two_unbound_attrs"}:
        phrase = (
            ", a blue object"
            if multi_subject_mode == "merge_gen_unbound_attr"
            else ", a blue tall object"
        )
        p_pos = prompt.index(phrase)
        nv.append(
            {
                "segment": 0,
                "excerpt": ", a",
                "left_context": prompt[max(0, p_pos - 16) : p_pos],
                "right_context": prompt[p_pos + 3 : min(len(prompt), p_pos + 19)],
            }
        )
        b_pos = p_pos + len(", a ")
        _add_row(
            "unbound_blue",
            {
                "segment": 0,
                "excerpt": "blue",
                "kind": "attribute",
                "atomic": True,
                "change_kind": ck_attr,
                "role": "final",
                "left_context": prompt[max(0, b_pos - 16) : b_pos],
                "right_context": prompt[b_pos + 4 : min(len(prompt), b_pos + 20)],
                "depends_on": [],
                "polarity": "affirmative",
            },
        )
        if multi_subject_mode == "gen_two_unbound_attrs":
            t_pos = b_pos + len("blue ")
            _add_row(
                "unbound_tall",
                {
                    "segment": 0,
                    "excerpt": "tall",
                    "kind": "attribute",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "final",
                    "left_context": prompt[max(0, t_pos - 16) : t_pos],
                    "right_context": prompt[t_pos + 4 : min(len(prompt), t_pos + 20)],
                    "depends_on": [],
                    "polarity": "affirmative",
                },
            )
            o_pos = t_pos + len("tall ")
        else:
            o_pos = b_pos + len("blue ")
        nv.append(
            {
                "segment": 0,
                "excerpt": "object",
                "left_context": prompt[max(0, o_pos - 16) : o_pos],
                "right_context": prompt[o_pos + 6 : min(len(prompt), o_pos + 22)],
            }
        )
    elif multi_subject_mode in {
        "merge_edit_retained_event",
        "edit_solo_retained_event",
        "merge_edit_retained_entity",
    }:
        m_pos = prompt.index(", make the woman smile")
        nv.append(
            {
                "segment": 0,
                "excerpt": ", make",
                "left_context": prompt[max(0, m_pos - 16) : m_pos],
                "right_context": prompt[m_pos + 6 : min(len(prompt), m_pos + 22)],
            }
        )
        w_pos = m_pos + len(", make ")
        woman_idx = _add_row(
            "the woman",
            {
                "segment": 0,
                "excerpt": "the woman",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_pose,
                "role": "retained",
                "left_context": prompt[max(0, w_pos - 16) : w_pos],
                "right_context": prompt[w_pos + 9 : min(len(prompt), w_pos + 25)],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        s_pos = w_pos + len("the woman ")
        _add_row(
            "woman_smile",
            {
                "segment": 0,
                "excerpt": "smile",
                "kind": "event",
                "atomic": True,
                "change_kind": ck_pose,
                "role": "final",
                "left_context": prompt[max(0, s_pos - 16) : s_pos],
                "right_context": prompt[s_pos + 5 : min(len(prompt), s_pos + 21)],
                "depends_on": [woman_idx],
                "polarity": "affirmative",
            },
        )

    candle_idx: int | None = None
    if use_ternary_pos or multi_subject_mode == "merge_into_oranges":
        candle_prefix = ", a " if is_generation else ", add a "
        c_pos = prompt.index(f"{candle_prefix}candle") + len(candle_prefix)
        candle_idx = _add_row(
            "candle",
            {
                "segment": 0,
                "excerpt": "candle",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": prompt[max(0, c_pos - 16) : c_pos],
                "right_context": prompt[c_pos + 6 : min(len(prompt), c_pos + 22)],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        if not is_generation:
            _add_nv_before(", add a", "candle")

    plate_idx: int | None = None
    if has_pos_rel:
        prep = {
            "on": "to the plate",
            "in": "in the plate",
            "above": "above the plate",
        }[positive_rel_kind]
        rel_frag = f"{prep} beside the candle" if use_ternary_pos else prep
        p_offset = prompt.index(rel_frag) + len(prep) - len("plate")
        plate_idx = _add_row(
            "plate",
            {
                "segment": 0,
                "excerpt": "plate",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_layout,
                "role": "final",
                "left_context": prompt[max(0, p_offset - 12) : p_offset],
                "right_context": prompt[p_offset + 5 : p_offset + 17],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        r_left, r_right = _span_ctx(rel_frag)
        if multi_subject_mode in {"merge_gen_empty_rel", "merge_gen_two_empty_rels"}:
            rel_deps = [plate_idx]
        else:
            rel_deps = [oranges_idx, plate_idx]
            if candle_idx is not None and use_ternary_pos:
                rel_deps.append(candle_idx)
        _add_row(
            "pos_rel",
            {
                "segment": 0,
                "excerpt": rel_frag,
                "kind": "relation",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": r_left,
                "right_context": r_right,
                "depends_on": rel_deps,
                "relation_type": positive_rel_kind,
                "relation_anchor": plate_idx,
                "polarity": "affirmative",
            },
        )
        if multi_subject_mode == "merge_gen_two_empty_rels":
            r2_frag = f"also {prep}"
            r2_pos = prompt.index(r2_frag) + len("also ")
            _add_row(
                "pos_rel2",
                {
                    "segment": 0,
                    "excerpt": prep,
                    "kind": "relation",
                    "atomic": True,
                    "change_kind": ck_add,
                    "role": "final",
                    "left_context": prompt[max(0, r2_pos - 16) : r2_pos],
                    "right_context": prompt[
                        r2_pos + len(prep) : min(len(prompt), r2_pos + len(prep) + 16)
                    ],
                    "depends_on": [plate_idx],
                    "relation_type": positive_rel_kind,
                    "relation_anchor": plate_idx,
                    "polarity": "affirmative",
                },
            )

    if multi_subject_mode == "merge_into_oranges":
        assert candle_idx is not None and plate_idx is not None
        cm_anchor = "a candle to the plate" if is_generation else "add a candle to the plate"
        cm_lead = "a candle " if is_generation else "add a candle "
        cm_pos = prompt.index(cm_anchor) + len(cm_lead)
        cm_left = prompt[max(0, cm_pos - 16) : cm_pos]
        cm_right = prompt[
            cm_pos + len("to the plate") : min(len(prompt), cm_pos + len("to the plate") + 16)
        ]
        _add_row(
            "candle_rel",
            {
                "segment": 0,
                "excerpt": "to the plate",
                "kind": "relation",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": cm_left,
                "right_context": cm_right,
                "depends_on": [candle_idx, plate_idx],
                "relation_type": "on",
                "relation_anchor": plate_idx,
                "polarity": "affirmative",
            },
        )
    elif multi_subject_mode == "two_ternaries":
        assert plate_idx is not None
        lime_prefix = ", a " if is_generation else ", add a "
        l_pos = prompt.index(f"{lime_prefix}lime") + len(lime_prefix)
        lime_idx = _add_row(
            "lime",
            {
                "segment": 0,
                "excerpt": "lime",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": prompt[max(0, l_pos - 16) : l_pos],
                "right_context": prompt[l_pos + 4 : min(len(prompt), l_pos + 20)],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        if not is_generation:
            _add_nv_before(", add a", "lime")
        pear_prefix = "a " if is_generation else "add a "
        pear_rel_frag = f"{prep} beside the lime"
        pear_clause = f"{pear_prefix}pear {pear_rel_frag}"
        p_pos = prompt.index(pear_clause) + len(pear_prefix)
        pear_idx = _add_row(
            "pear",
            {
                "segment": 0,
                "excerpt": "pear",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": prompt[max(0, p_pos - 16) : p_pos],
                "right_context": prompt[p_pos + 4 : min(len(prompt), p_pos + 20)],
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        if not is_generation:
            _add_nv_before(", add a", "pear")
        pr_left, pr_right = _span_ctx(pear_rel_frag)
        _add_row(
            "pear_rel",
            {
                "segment": 0,
                "excerpt": pear_rel_frag,
                "kind": "relation",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": pr_left,
                "right_context": pr_right,
                "depends_on": [pear_idx, plate_idx, lime_idx],
                "relation_type": positive_rel_kind,
                "relation_anchor": plate_idx,
                "polarity": "affirmative",
            },
        )

    if negated_rel_mode != "none":
        tc_left, tc_right = _span_ctx("tablecloth")
        cloth_idx = _add_row(
            "tablecloth",
            {
                "segment": 0,
                "excerpt": "tablecloth",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_attr,
                "role": "final",
                "left_context": tc_left,
                "right_context": tc_right,
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        if negated_rel_mode == "same_span":
            n_left, n_right = _span_ctx("not on the tablecloth")
            _add_row(
                "neg_row",
                {
                    "segment": 0,
                    "excerpt": "not on the tablecloth",
                    "kind": "negative",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "negative",
                    "left_context": n_left,
                    "right_context": n_right,
                    "depends_on": [oranges_idx, cloth_idx],
                    "negative_target": "predicate",
                    "requested_edit": False,
                    "negation_quote": "not",
                    "polarity": "negative",
                },
            )
            _add_row(
                "neg_rel",
                {
                    "segment": 0,
                    "excerpt": "not on the tablecloth",
                    "kind": "relation",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "final",
                    "left_context": n_left,
                    "right_context": n_right,
                    "depends_on": [oranges_idx, cloth_idx],
                    "relation_type": "on",
                    "relation_anchor": cloth_idx,
                    "negation_quote": "not",
                    "polarity": "negative",
                },
            )
        elif negated_rel_mode == "disjoint_attr":
            d_left, d_right = _span_ctx("do not place red ones")
            r_left, r_right = _span_ctx("on the tablecloth")
            _add_row(
                "neg_row",
                {
                    "segment": 0,
                    "excerpt": "do not place red ones",
                    "kind": "negative",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "negative",
                    "left_context": d_left,
                    "right_context": d_right,
                    "depends_on": [oranges_idx, cloth_idx],
                    "negative_target": "predicate",
                    "requested_edit": False,
                    "negation_quote": "not",
                    "polarity": "negative",
                },
            )
            a_left, a_right = _span_ctx("red")
            _add_row(
                "neg_attr",
                {
                    "segment": 0,
                    "excerpt": "red",
                    "kind": "attribute",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "final",
                    "left_context": a_left,
                    "right_context": a_right,
                    "depends_on": [oranges_idx],
                    "polarity": "affirmative",
                },
            )
            _add_row(
                "neg_rel",
                {
                    "segment": 0,
                    "excerpt": "on the tablecloth",
                    "kind": "relation",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "final",
                    "left_context": r_left,
                    "right_context": r_right,
                    "depends_on": [oranges_idx, cloth_idx],
                    "relation_type": "on",
                    "relation_anchor": cloth_idx,
                    "polarity": "affirmative",
                },
            )
        else:  # disjoint_span or disjoint_event
            d_left, d_right = _span_ctx("do not place them")
            r_left, r_right = _span_ctx("on the tablecloth")
            _add_row(
                "neg_row",
                {
                    "segment": 0,
                    "excerpt": "do not place them",
                    "kind": "negative",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "negative",
                    "left_context": d_left,
                    "right_context": d_right,
                    "depends_on": [oranges_idx, cloth_idx],
                    "negative_target": "predicate",
                    "requested_edit": False,
                    "negation_quote": "not",
                    "polarity": "negative",
                },
            )
            if negated_rel_mode == "disjoint_event":
                e_pos = prompt.index("do not place them") + len("do not ")
                _add_row(
                    "neg_event",
                    {
                        "segment": 0,
                        "excerpt": "place",
                        "kind": "event",
                        "atomic": True,
                        "change_kind": ck_attr,
                        "role": "final",
                        "left_context": prompt[max(0, e_pos - 16) : e_pos],
                        "right_context": prompt[e_pos + 5 : min(len(prompt), e_pos + 21)],
                        "depends_on": [oranges_idx, cloth_idx],
                        "polarity": "affirmative",
                    },
                )
            _add_row(
                "neg_rel",
                {
                    "segment": 0,
                    "excerpt": "on the tablecloth",
                    "kind": "relation",
                    "atomic": True,
                    "change_kind": ck_attr,
                    "role": "final",
                    "left_context": r_left,
                    "right_context": r_right,
                    "depends_on": [oranges_idx, cloth_idx],
                    "relation_type": "on",
                    "relation_anchor": cloth_idx,
                    "polarity": "affirmative",
                },
            )

    if inverse_mode != "none":
        ch_left, ch_right = _span_ctx("cherry")
        cherry_idx = _add_row(
            "cherry",
            {
                "segment": 0,
                "excerpt": "cherry",
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": ch_left,
                "right_context": ch_right,
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        inv_left, inv_right = _span_ctx("on the oranges")
        _add_row(
            "inv_rel",
            {
                "segment": 0,
                "excerpt": "on the oranges",
                "kind": "relation",
                "atomic": True,
                "change_kind": ck_add,
                "role": "final",
                "left_context": inv_left,
                "right_context": inv_right,
                "depends_on": [cherry_idx, oranges_idx],
                "relation_type": "on",
                "relation_anchor": oranges_idx,
                "polarity": "affirmative",
            },
        )
        _add_nv(", a ")

    for u_name in unrelated_names:
        u_left, u_right = _span_ctx(u_name)
        _add_row(
            u_name,
            {
                "segment": 0,
                "excerpt": u_name,
                "kind": "entity",
                "atomic": True,
                "change_kind": ck_attr,
                "role": "final",
                "left_context": u_left,
                "right_context": u_right,
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
        )
        _add_nv_before("keep the", u_name)

    ledger = _v6_edit_ledger(
        prompt,
        rows,
        non_visual=nv,
        edit_instruction=not is_generation,
    )
    span_for_row: dict[str, tuple[int, int]] = {}
    for key, r_idx in idx_map.items():
        excerpt = rows[r_idx]["excerpt"]
        left_c = rows[r_idx]["left_context"]
        right_c = rows[r_idx]["right_context"]
        needle = left_c + excerpt + right_c
        pos = prompt.index(needle) + len(left_c)
        span_for_row[key] = (pos, pos + len(excerpt))

    req_by_key: dict[str, int] = {}
    for key, (s_start, s_end) in span_for_row.items():
        expected_kind = RequirementKind(rows[idx_map[key]]["kind"])
        req_by_key[key] = next(
            i
            for i, r in enumerate(ledger.requirements)
            if r.kind is expected_kind and r.source.start == s_start and r.source.end == s_end
        )
    return prompt, ledger, req_by_key, span_for_row, unrelated_names, count_phrase, qty_word


@settings(deadline=None)
@given(
    is_generation=st.booleans(),
    subject_satisfied=st.booleans(),
    relation_satisfied=st.booleans(),
    positive_rel_kind=st.sampled_from(["none", "on", "in", "above"]),
    pos_rel_lf_state=st.sampled_from(["ok", "refused", "unknown", "absent", "mixed"]),
    count_lf_state=st.sampled_from(["ok", "unknown", "absent", "mixed"]),
    attr_lf_state=st.sampled_from(["none", "ok", "unknown", "absent", "mixed"]),
    with_retained_dependent=st.booleans(),
    with_sibling_add_in_rel=st.booleans(),
    negated_rel_mode=st.sampled_from(
        ["none", "same_span", "disjoint_span", "disjoint_attr", "disjoint_event"]
    ),
    multi_subject_mode=st.sampled_from(
        [
            "none",
            "merge_into_oranges",
            "merge_ternary_into_bowl",
            "two_ternaries",
            "merge_attr_into_bowl",
            "merge_gen_empty_rel",
            "merge_gen_two_empty_rels",
            "merge_gen_unbound_attr",
            "gen_two_unbound_attrs",
            "merge_edit_retained_event",
            "edit_solo_retained_event",
            "merge_edit_retained_entity",
        ]
    ),
    propose_negated_rel=st.booleans(),
    with_duplicate_plate=st.booleans(),
    inverse_mode=st.sampled_from(["none", "separate", "merged"]),
    unrelated_count=st.integers(min_value=0, max_value=2),
    host_verify_mode=st.sampled_from(["valid", "none", "wrong_keep_item", "low_iou"]),
    touch_mode=st.sampled_from(
        [
            "clear",
            "touch_unrelated",
            "touch_left_plate",
            "touch_woman",
            "touch_tablecloth",
            "touch_candle",
            "graze_existing",
        ]
    ),
)
def test_property_protected_occludable_partition_preserves_unrelated_and_exempts_bound_host(
    is_generation: bool,
    subject_satisfied: bool,
    relation_satisfied: bool,
    positive_rel_kind: str,
    pos_rel_lf_state: str,
    count_lf_state: str,
    attr_lf_state: str,
    with_retained_dependent: bool,
    with_sibling_add_in_rel: bool,
    negated_rel_mode: str,
    multi_subject_mode: str,
    propose_negated_rel: bool,
    with_duplicate_plate: bool,
    inverse_mode: str,
    unrelated_count: int,
    host_verify_mode: str,
    touch_mode: str,
) -> None:
    """Invariant: only the single bound subject entity leaves protected; unrelated/retained/
    sibling/duplicate-text kept entities and negated anchors stay zero-overlap protected; a host
    is exempted iff bound by exact anchor_id through a positive on/in relation at >= min IoU."""
    has_pos_rel = positive_rel_kind != "none"
    # In generation mode, edit-specific change_kinds do not exist; sibling/retained distinctions
    # apply to edit_job=edit-v1 ledgers, so normalize edit-only flags when is_generation=True.
    r5_gen_modes = {"merge_gen_unbound_attr", "gen_two_unbound_attrs"}
    r5_edit_modes = {
        "merge_edit_retained_event",
        "edit_solo_retained_event",
        "merge_edit_retained_entity",
    }
    rel_required_modes = {
        "merge_into_oranges",
        "merge_ternary_into_bowl",
        "two_ternaries",
        "merge_gen_empty_rel",
        "merge_gen_two_empty_rels",
    }
    if is_generation:
        with_retained_dependent = False
        with_sibling_add_in_rel = False
        if multi_subject_mode in r5_edit_modes:
            multi_subject_mode = "none"
    elif multi_subject_mode in {"merge_gen_empty_rel", "merge_gen_two_empty_rels", *r5_gen_modes}:
        multi_subject_mode = "none"
    if inverse_mode == "separate":
        # Separate cherry group uses existing visible oranges as its anchor, as in Case 4.
        subject_satisfied = True
    if not has_pos_rel:
        pos_rel_lf_state = "ok"
        with_sibling_add_in_rel = False
        with_duplicate_plate = False
        if multi_subject_mode in rel_required_modes:
            multi_subject_mode = "none"
    if with_sibling_add_in_rel:
        multi_subject_mode = "none"
    if multi_subject_mode in {
        "merge_ternary_into_bowl",
        "two_ternaries",
        "merge_attr_into_bowl",
        "merge_gen_empty_rel",
        "merge_gen_two_empty_rels",
        *r5_gen_modes,
        *r5_edit_modes,
    }:
        with_retained_dependent = False
        inverse_mode = "none"
        propose_negated_rel = False
    if (
        multi_subject_mode == "merge_attr_into_bowl"
        and negated_rel_mode != "disjoint_attr"
        and attr_lf_state == "none"
    ):
        attr_lf_state = "unknown"
    with_attr = attr_lf_state != "none"

    (
        prompt,
        ledger,
        req_by_key,
        span_for_row,
        unrelated_names,
        count_phrase,
        qty_word,
    ) = _cached_property_ledger(
        is_generation,
        positive_rel_kind,
        with_retained_dependent,
        with_sibling_add_in_rel,
        negated_rel_mode,
        multi_subject_mode,
        with_duplicate_plate,
        inverse_mode,
        unrelated_count,
        with_attr,
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED

    lf_patches: dict[tuple[int | None, int | None], dict[str, Any]] = {}
    if has_pos_rel and pos_rel_lf_state != "ok":
        pos_rel_req = ledger.requirements[req_by_key["pos_rel"]]
        lf_patches[(pos_rel_req.source.start, pos_rel_req.source.end)] = {
            "refused": {
                "status": "refused",
                "reasons": ("relation_anchor_not_located",),
                "polarity": "affirmative",
                "relation": None,
            },
            "unknown": {"status": "unknown", "polarity": "unknown", "relation": None},
            "absent": {"status": "absent", "polarity": None, "relation": None},
            "mixed": {"status": "mixed", "polarity": "mixed", "relation": None},
        }[pos_rel_lf_state]
    if count_lf_state != "ok":
        cnt_req = ledger.requirements[req_by_key["count_oranges"]]
        lf_patches[(cnt_req.source.start, cnt_req.source.end)] = {
            "unknown": {"status": "unknown", "polarity": "unknown", "count": None},
            "absent": {"status": "absent", "polarity": None, "count": None},
            "mixed": {"status": "mixed", "polarity": "mixed", "count": None},
        }[count_lf_state]
    if with_attr and attr_lf_state != "ok":
        attr_req = ledger.requirements[req_by_key["attr_oranges"]]
        lf_patches[(attr_req.source.start, attr_req.source.end)] = {
            "unknown": {"status": "unknown", "polarity": "unknown"},
            "absent": {"status": "absent", "polarity": None},
            "mixed": {"status": "mixed", "polarity": "mixed"},
        }[attr_lf_state]
    if lf_patches:
        assert ledger.language_fields is not None
        broken_items = tuple(
            item.model_copy(update=lf_patches[(item.start, item.end)])
            if (item.start, item.end) in lf_patches
            else item
            for item in ledger.language_fields.items
        )
        ledger = ledger.model_copy(
            update={
                "language_fields": ledger.language_fields.model_copy(update={"items": broken_items})
            }
        )

    if multi_subject_mode in {"merge_ternary_into_bowl", "merge_gen_empty_rel"}:
        violated_keys = {"bowl", "pos_rel"}
        proposal_target = "bowl"
    elif multi_subject_mode == "two_ternaries":
        violated_keys = {"pos_rel", "pear_rel"}
        proposal_target = "oranges"
    elif multi_subject_mode == "merge_gen_two_empty_rels":
        violated_keys = {"pos_rel", "pos_rel2"}
        proposal_target = "oranges"
    elif multi_subject_mode == "merge_attr_into_bowl":
        attr_key = "attr_oranges" if with_attr else "neg_attr"
        violated_keys = {"bowl", attr_key}
        proposal_target = "bowl"
    elif multi_subject_mode == "merge_gen_unbound_attr":
        violated_keys = {"bowl", "unbound_blue"}
        proposal_target = "bowl"
    elif multi_subject_mode == "gen_two_unbound_attrs":
        violated_keys = {"unbound_blue", "unbound_tall"}
        proposal_target = "object"
    elif multi_subject_mode == "merge_edit_retained_event":
        violated_keys = {"bowl", "woman_smile"}
        proposal_target = "bowl"
    elif multi_subject_mode == "edit_solo_retained_event":
        violated_keys = {"woman_smile"}
        proposal_target = "woman"
    elif multi_subject_mode == "merge_edit_retained_entity":
        violated_keys = {"bowl", "the woman"}
        proposal_target = "bowl"
    else:
        violated_keys = {"count_oranges"}
        proposal_target = "oranges"
        if with_attr:
            violated_keys.add("attr_oranges")
        if not subject_satisfied:
            violated_keys.add("oranges")
        if with_retained_dependent:
            violated_keys.add("held by the woman")
        if has_pos_rel and not relation_satisfied:
            violated_keys.add("pos_rel")
        if negated_rel_mode != "none" and propose_negated_rel:
            violated_keys.add("neg_rel")
        if multi_subject_mode == "merge_into_oranges":
            violated_keys.add("candle_rel")
        if inverse_mode == "merged":
            violated_keys.add("inv_rel")
        elif inverse_mode == "separate":
            violated_keys.add("cherry")

    violated_indices_set = {req_by_key[k] for k in violated_keys}
    cherry_idx_in_ledger = req_by_key.get("cherry")
    neg_attr_idx_in_ledger = req_by_key.get("neg_attr")
    verdict_tuple = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in violated_indices_set
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED
            if (
                (i == cherry_idx_in_ledger and inverse_mode == "separate")
                or i == neg_attr_idx_in_ledger
            )
            else ObservationType.VISIBLE,
            "Seen.",
        )
        for i in range(len(ledger.requirements))
    )
    proposals = {
        req_by_key[k]: add("cherry" if k == "cherry" else proposal_target) for k in violated_keys
    }
    limits = replace(
        LIMITS,
        max_occlusion_fraction=0.2,
        ordinal_requests=True,
        automatic=True,
        max_placement_context_bytes=8192,
    )
    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdict_tuple,
        proposals=proposals,
        policy=approved(placement_approval="review_required"),
        limits=limits,
    )
    if (
        (has_pos_rel and pos_rel_lf_state != "ok")
        or (negated_rel_mode != "none" and propose_negated_rel)
        or multi_subject_mode != "none"
        or inverse_mode == "merged"
    ):
        assert not plan.groups
        if has_pos_rel and pos_rel_lf_state != "ok":
            assert req_by_key["plate"] not in relation_hosts(ledger, verdict_tuple, list(proposals))
            if (
                multi_subject_mode == "none"
                and inverse_mode != "merged"
                and not (negated_rel_mode != "none" and propose_negated_rel)
            ):
                assert PlacementCode.RELATION_UNESTABLISHED in set(plan.failures.values())
                assert set(plan.failures.values()) <= {
                    PlacementCode.RELATION_UNESTABLISHED,
                    PlacementCode.NOT_ATTEMPTED,
                }
            else:
                assert PlacementCode.RELATION_UNESTABLISHED in set(
                    plan.failures.values()
                ) or PlacementCode.TARGET_AMBIGUOUS in set(plan.failures.values())
            return
        assert PlacementCode.RELATION_UNESTABLISHED in set(
            plan.failures.values()
        ) or PlacementCode.TARGET_AMBIGUOUS in set(plan.failures.values())
        if (
            multi_subject_mode == "merge_into_oranges"
            and not (
                (negated_rel_mode != "none" and propose_negated_rel)
                or inverse_mode == "merged"
                or positive_rel_kind != "on"
            )
        ) or multi_subject_mode in {
            "merge_ternary_into_bowl",
            "two_ternaries",
            "merge_attr_into_bowl",
            "merge_gen_empty_rel",
            "merge_gen_two_empty_rels",
            "merge_gen_unbound_attr",
            "gen_two_unbound_attrs",
            "merge_edit_retained_event",
            "edit_solo_retained_event",
            "merge_edit_retained_entity",
        }:
            assert PlacementCode.TARGET_AMBIGUOUS in set(plan.failures.values())
        return

    assert not plan.failures
    group = next(g for g in plan.groups if g.target == "oranges")
    if has_pos_rel:
        assert (group.relation, group.anchor_name) == (positive_rel_kind, "plate")
        assert group.anchor_id == ledger.requirements[req_by_key["plate"]].id
    else:
        assert group.relation is None and group.anchor_name is None and group.anchor_id is None

    # Every unrelated/retained/sibling/duplicate-text/negated-anchor entity must stay in keep!
    must_keep_keys = [
        k
        for k in (
            "plate",
            "left_plate",
            "the woman",
            "bench",
            "candle",
            "tablecloth",
            *unrelated_names,
        )
        if k in req_by_key
    ]
    for k in must_keep_keys:
        assert req_by_key[k] in group.keep_indices
        assert req_by_key[k] in group.visible_keep_indices
    if not with_sibling_add_in_rel:
        assert req_by_key["oranges"] not in group.keep_indices
    if has_pos_rel:
        assert req_by_key["pos_rel"] not in group.keep_indices

    # Disjoint kept boxes on 0..1000 grid.
    plate_box = [107, 479, 882, 933]
    left_plate_box = [20, 20, 120, 120]
    woman_box = [130, 20, 230, 120]
    bench_box = [240, 20, 340, 120]
    candle_box = [350, 20, 450, 120]
    tablecloth_box = [460, 20, 560, 120]
    unrelated_boxes = ([570, 20, 670, 120], [680, 20, 780, 120])[:unrelated_count]
    box_for_req: dict[int, list[int]] = {}
    if "oranges" in req_by_key and req_by_key["oranges"] in group.visible_keep_indices:
        box_for_req[req_by_key["oranges"]] = [221, 356, 531, 811]
    if "plate" in req_by_key:
        box_for_req[req_by_key["plate"]] = plate_box
    if "left_plate" in req_by_key:
        box_for_req[req_by_key["left_plate"]] = left_plate_box
    if "the woman" in req_by_key:
        box_for_req[req_by_key["the woman"]] = woman_box
    if "bench" in req_by_key:
        box_for_req[req_by_key["bench"]] = bench_box
    if "candle" in req_by_key:
        box_for_req[req_by_key["candle"]] = candle_box
    if "tablecloth" in req_by_key:
        box_for_req[req_by_key["tablecloth"]] = tablecloth_box
    for u_name, u_box in zip(unrelated_names, unrelated_boxes, strict=True):
        box_for_req[req_by_key[u_name]] = u_box

    keep_payload = {
        f"k{pos}": {
            "item": ledger.requirements[idx].text,
            "boxes": [box_for_req[idx]] if idx in box_for_req else [],
        }
        for pos, idx in enumerate(group.keep_indices)
    }

    existing_oranges = [[221, 356, 531, 811], [492, 271, 771, 705]]
    # Place 3 clear same-scale boxes depending on relation geometry.
    if positive_rel_kind in {"none", "on", "in"}:
        # Inside/straddling plate_box (107, 479, 882, 933), disjoint from top-row kept boxes.
        clear_boxes = [[15, 500, 200, 740], [780, 550, 970, 790], [700, 355, 890, 603]]
    else:
        # "above": must sit above plate_box[1]=479 and disjoint from top-row kept boxes (y<=120).
        clear_boxes = [[20, 200, 210, 440], [300, 200, 490, 440], [780, 200, 970, 440]]

    first_box = clear_boxes[0]
    second_box = clear_boxes[1]
    third_box = clear_boxes[2]
    if touch_mode == "touch_unrelated" and unrelated_boxes:
        first_box = [unrelated_boxes[0][0] + 10, 40, unrelated_boxes[0][2] + 90, 280]
    elif touch_mode == "touch_left_plate" and "left_plate" in req_by_key:
        first_box = [40, 40, 230, 280]
    elif touch_mode == "touch_woman" and "the woman" in req_by_key:
        first_box = [150, 40, 340, 280]
    elif touch_mode == "touch_tablecloth" and "tablecloth" in req_by_key:
        first_box = [480, 40, 670, 280]
    elif touch_mode == "touch_candle" and "candle" in req_by_key:
        first_box = [370, 40, 560, 280]
    elif touch_mode == "graze_existing" and positive_rel_kind in {"none", "on", "in"}:
        first_box = [755, 700, 1000, 885]
        second_box = [15, 500, 200, 740]

    reply: dict[str, Any] = {
        "object": "oranges",
        "count_form": "total" if is_generation else "delta",
        "count_value": 5 if is_generation else 3,
        "count_span": count_phrase,
        "existing_boxes": existing_oranges,
        "visible_count": 2,
        **({"keep": keep_payload} if group.keep_indices else {}),
        "scene_objects": [],
        "new_boxes": [first_box, second_box, third_box],
        "status": "proposed",
    }
    if has_pos_rel:
        assert "plate" in req_by_key
        plate_pos = group.keep_indices.index(req_by_key["plate"])
        if host_verify_mode == "valid":
            keep_item = f"k{plate_pos}"
            anchor_box = plate_box
        elif host_verify_mode == "none":
            keep_item = "none"
            anchor_box = plate_box
        elif host_verify_mode == "wrong_keep_item":
            if "left_plate" in req_by_key:
                keep_item = f"k{group.keep_indices.index(req_by_key['left_plate'])}"
            elif unrelated_names:
                keep_item = f"k{group.keep_indices.index(req_by_key[unrelated_names[0]])}"
            else:
                keep_item = "none"
            anchor_box = plate_box
        else:  # low_iou
            keep_item = f"k{plate_pos}"
            anchor_box = [0, 479, 1000, 933]  # IoU = 0.775 * 454 / (1.0 * 454) = 0.775 < 0.9
            if positive_rel_kind == "above":
                anchor_box = [0, 479, 1000, 933]
        reply["anchor"] = {
            "name": "plate",
            "relation": positive_rel_kind,
            "keep_item": keep_item,
            "box": anchor_box,
        }
    if negated_rel_mode != "none":
        reply["forbidden_conflict"] = "none"

    qty_start = span_for_row["count_oranges"][0]
    count_verdicts = (
        PromptCountVerdict(
            ledger.original_prompt_sha256,
            (ledger.requirements[req_by_key["oranges"]].id,),
            "total" if is_generation else "added",
            "single",
            5 if is_generation else 3,
            None,
            (qty_start, qty_start + len(qty_word)),
            span_for_row["oranges"],
        ),
    )
    decision = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, reply),
        limits,
        original_prompt=prompt,
        count_verdicts=count_verdicts,
    )

    if with_sibling_add_in_rel and not relation_satisfied:
        # Quantified count authorization also fails closed when a group relation names 2 add items.
        assert decision.code is PlacementCode.COUNT_VERDICT_REQUIRED
        return

    touched_kept = (
        (touch_mode == "touch_unrelated" and bool(unrelated_boxes))
        or (touch_mode == "touch_left_plate" and "left_plate" in req_by_key)
        or (touch_mode == "touch_woman" and "the woman" in req_by_key)
        or (touch_mode == "touch_tablecloth" and "tablecloth" in req_by_key)
        or (touch_mode == "touch_candle" and "candle" in req_by_key)
    )
    host_verified = positive_rel_kind in {"on", "in"} and host_verify_mode == "valid"
    # For "none" or unverified host ("on"/"in" without valid verification),
    # clear_boxes inside/straddling plate_box touch plate_box -> TOUCHES_PROTECTED.
    touches_unverified_plate = (
        has_pos_rel and positive_rel_kind in {"on", "in"} and not host_verified
    )
    if touched_kept or touches_unverified_plate:
        assert decision.code is PlacementCode.TOUCHES_PROTECTED
    else:
        assert decision.code is None
        for k in must_keep_keys:
            if k == "plate" and host_verified:
                continue
            r_idx = req_by_key[k]
            if r_idx in box_for_req:
                norm_box = tuple(v / 1000.0 for v in box_for_req[r_idx])
                assert norm_box in decision.protected
        if "plate" in req_by_key and host_verified:
            norm_plate = tuple(v / 1000.0 for v in plate_box)
            assert norm_plate not in decision.protected
            assert norm_plate in decision.occludables
        for ex in existing_oranges:
            norm_ex = tuple(v / 1000.0 for v in ex)
            assert norm_ex not in decision.protected
            assert norm_ex in decision.occludables


def test_r2_f1_disjoint_predicate_negative_and_relation_end_to_end() -> None:
    """R2-F1 (P1): disjoint-span predicate NEGATIVE + affirmative RELATION never binds a host."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True, max_occlusion_fraction=0.2)
    policy = approved(placement_approval="review_required")

    # 1. EN split clause: NEGATIVE "do not place them" + affirmative RELATION "on the tablecloth".
    en_prompt = "Add three oranges, do not place them on the tablecloth."
    en_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", do not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place them",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place them ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    en_nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}]
    en_ledger = _v6_edit_ledger(en_prompt, en_rows, non_visual=en_nv)
    assert en_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    en_by = {(r.text, r.kind): idx for idx, r in enumerate(en_ledger.requirements)}
    cnt_i = en_by[("three oranges", RequirementKind.COUNT)]
    cloth_i = en_by[("tablecloth", RequirementKind.ENTITY)]
    neg_i = en_by[("do not place them", RequirementKind.NEGATIVE)]
    rel_i = en_by[("on the tablecloth", RequirementKind.RELATION)]
    en_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == cnt_i else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == cnt_i else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(en_ledger.requirements))
    )
    assert relation_hosts(en_ledger, en_verdicts, [cnt_i, rel_i, cloth_i]) == {}
    plan = placement_proposal_groups(
        ledger=en_ledger,
        verdicts=en_verdicts,
        proposals={cnt_i: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not plan.failures and len(plan.groups) == 1
    (group,) = plan.groups
    assert group.relation is None and group.anchor_name is None and group.anchor_id is None
    assert cloth_i in group.keep_indices and cloth_i in group.visible_keep_indices
    assert group.forbidden_indices == (neg_i,)

    cloth_box = [100, 400, 900, 950]
    inside_cloth = [[150, 500, 320, 700], [380, 500, 550, 700], [610, 500, 780, 700]]
    clear_boxes = [[100, 100, 270, 300], [330, 100, 500, 300], [560, 100, 730, 300]]
    keep_payload = {
        f"k{pos}": {
            "item": en_ledger.requirements[idx].text,
            "boxes": [cloth_box] if idx == cloth_i else [],
        }
        for pos, idx in enumerate(group.keep_indices)
    }
    base_reply = {
        "object": "oranges",
        "count_form": "delta",
        "count_value": 3,
        "count_span": "three oranges",
        "existing_boxes": [],
        "visible_count": 0,
        "keep": keep_payload,
        "scene_objects": [],
        "forbidden_conflict": "none",
        "status": "proposed",
    }
    bad_decision = validate_placement(
        en_ledger,
        group,
        parse_placement_reply(en_ledger, group, limits, {**base_reply, "new_boxes": inside_cloth}),
        limits,
        original_prompt=en_prompt,
        count_verdicts=(
            PromptCountVerdict(
                en_ledger.original_prompt_sha256,
                (en_ledger.requirements[en_by[("oranges", RequirementKind.ENTITY)]].id,),
                "added",
                "single",
                3,
                None,
                (4, 9),
                (10, 17),
            ),
        ),
    )
    assert bad_decision.code is PlacementCode.TOUCHES_PROTECTED

    good_decision = validate_placement(
        en_ledger,
        group,
        parse_placement_reply(en_ledger, group, limits, {**base_reply, "new_boxes": clear_boxes}),
        limits,
        original_prompt=en_prompt,
        count_verdicts=(
            PromptCountVerdict(
                en_ledger.original_prompt_sha256,
                (en_ledger.requirements[en_by[("oranges", RequirementKind.ENTITY)]].id,),
                "added",
                "single",
                3,
                None,
                (4, 9),
                (10, 17),
            ),
        ),
    )
    assert good_decision.code is None
    assert tuple(v / 1000.0 for v in cloth_box) in good_decision.protected
    with pytest.raises(AutomaticPlacementError) as exc_info:
        check_selection(
            tuple(tuple(b) for b in inside_cloth),
            expected_count=3,
            width=1000,
            height=1000,
            limits=_auto_add_settings(),
            protected_boxes=good_decision.protected,
            plan_region_boxes=tuple(tuple(b) for b in inside_cloth),
        )
    assert exc_info.value.reason_code == REASON_PROTECTED_OVERLAP

    # 2. VI split clause: "Thêm ba quả cam, đừng đặt chúng trên khăn trải bàn."
    vi_prompt = "Thêm ba quả cam, đừng đặt chúng trên khăn trải bàn."
    vi_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "quả cam",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "ba ",
            "right_context": ", đừng",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "ba quả cam",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Thêm ",
            "right_context": ", đừng",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "ba",
            "count_noun_quote": "quả cam",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "khăn trải bàn",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "trên ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "đừng đặt chúng",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "cam, ",
            "right_context": " trên",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "đừng",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "trên khăn trải bàn",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "chúng ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    vi_nv = [{"segment": 0, "excerpt": "Thêm", "left_context": "", "right_context": " ba"}]
    vi_ledger = _v6_edit_ledger(vi_prompt, vi_rows, non_visual=vi_nv)
    assert vi_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    vi_by = {(r.text, r.kind): idx for idx, r in enumerate(vi_ledger.requirements)}
    vi_cnt = vi_by[("ba quả cam", RequirementKind.COUNT)]
    vi_cloth = vi_by[("khăn trải bàn", RequirementKind.ENTITY)]
    vi_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == vi_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == vi_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(vi_ledger.requirements))
    )
    assert relation_hosts(vi_ledger, vi_verdicts, [vi_cnt, vi_cloth]) == {}
    vi_plan = placement_proposal_groups(
        ledger=vi_ledger,
        verdicts=vi_verdicts,
        proposals={vi_cnt: add("quả cam")},
        policy=policy,
        limits=limits,
    )
    assert not vi_plan.failures and len(vi_plan.groups) == 1
    assert vi_plan.groups[0].relation is None
    assert vi_cloth in vi_plan.groups[0].visible_keep_indices

    # 3. Paired positive host + disjoint negated relation: binds only "plate".
    paired_prompt = "Add three oranges to the plate, do not place them on the tablecloth."
    paired_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": " to the plate",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " to the plate",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "to the ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ", do not",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place them",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "plate, ",
            "right_context": " on the",
            "depends_on": [0, 4],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place them ",
            "right_context": ".",
            "depends_on": [0, 4],
            "relation_type": "on",
            "relation_anchor": 4,
            "polarity": "affirmative",
        },
    ]
    paired_ledger = _v6_edit_ledger(paired_prompt, paired_rows, non_visual=en_nv)
    p_by = {(r.text, r.kind): idx for idx, r in enumerate(paired_ledger.requirements)}
    p_cnt = p_by[("three oranges", RequirementKind.COUNT)]
    p_plate = p_by[("plate", RequirementKind.ENTITY)]
    p_cloth = p_by[("tablecloth", RequirementKind.ENTITY)]
    p_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == p_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == p_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(paired_ledger.requirements))
    )
    p_plan = placement_proposal_groups(
        ledger=paired_ledger,
        verdicts=p_verdicts,
        proposals={p_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not p_plan.failures and len(p_plan.groups) == 1
    assert (p_plan.groups[0].relation, p_plan.groups[0].anchor_name) == ("on", "plate")
    assert p_plan.groups[0].anchor_id == paired_ledger.requirements[p_plate].id
    assert p_cloth in p_plan.groups[0].keep_indices

    # 4. Contained negative vs positive sharing same entities: "on the table, not below the table".
    same_ent_prompt = "Add three oranges on the table, not below the table."
    same_ent_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "table",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the table",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ", not",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "not below the table",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "table, ",
            "right_context": ".",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "below the table",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "not ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "below",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    same_ledger = _v6_edit_ledger(same_ent_prompt, same_ent_rows, non_visual=en_nv)
    s_by = {(r.text, r.kind): idx for idx, r in enumerate(same_ledger.requirements)}
    s_cnt = s_by[("three oranges", RequirementKind.COUNT)]
    s_table = s_by[("table", RequirementKind.ENTITY)]
    s_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == s_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == s_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(same_ledger.requirements))
    )
    s_plan = placement_proposal_groups(
        ledger=same_ledger,
        verdicts=s_verdicts,
        proposals={s_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not s_plan.failures and len(s_plan.groups) == 1
    assert (s_plan.groups[0].relation, s_plan.groups[0].anchor_name) == ("on", "table")
    assert s_plan.groups[0].anchor_id == same_ledger.requirements[s_table].id

    # 5. Uncontained disjoint predicate negative sharing {oranges, table} with two relations
    # fails closed.
    amb_prompt = "Add three oranges, do not place them on the table, place them below the table."
    amb_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", do not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "table",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", place",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place them",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "on the table",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place them ",
            "right_context": ", place",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "below the table",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place them ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "below",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    amb_nv = [
        {"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"},
        {
            "segment": 0,
            "excerpt": "place them",
            "left_context": "table, ",
            "right_context": " below",
        },
    ]
    amb_ledger = _v6_edit_ledger(amb_prompt, amb_rows, non_visual=amb_nv)
    a_by = {(r.text, r.kind): idx for idx, r in enumerate(amb_ledger.requirements)}
    a_cnt = a_by[("three oranges", RequirementKind.COUNT)]
    a_table = a_by[("table", RequirementKind.ENTITY)]
    a_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == a_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == a_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(amb_ledger.requirements))
    )
    assert relation_hosts(amb_ledger, a_verdicts, [a_cnt, a_table]) == {}
    a_plan = placement_proposal_groups(
        ledger=amb_ledger,
        verdicts=a_verdicts,
        proposals={a_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not a_plan.failures and len(a_plan.groups) == 1
    assert a_plan.groups[0].relation is None and a_table in a_plan.groups[0].visible_keep_indices


def test_r2_f1_class_sweep_revisions_spans_targets_and_dependencies() -> None:
    """R2-F1 sweep: span present/absent, depends_on targets, negative_target modes, v5/v6/off."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    policy = approved(placement_approval="review_required")

    # 1. v5 (required and off) + spanless NEGATIVE forms.
    v5_prompt = "Add three oranges, do not place them on the tablecloth."
    v5_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place them",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    for with_lf in (True, False):
        v5_ledger = _v5_edit_ledger(v5_prompt, v5_rows, with_language_fields=with_lf)
        v5_by = {(r.text, r.kind): idx for idx, r in enumerate(v5_ledger.requirements)}
        v5_cnt = v5_by[("three oranges", RequirementKind.COUNT)]
        v5_cloth = v5_by[("tablecloth", RequirementKind.ENTITY)]
        v5_rel = v5_by[("on the tablecloth", RequirementKind.RELATION)]
        v5_verdicts = tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == v5_cnt else RequirementStatus.SATISFIED,
                ObservationType.NOT_OBSERVED if i == v5_cnt else ObservationType.VISIBLE,
                "Checked.",
            )
            for i in range(len(v5_ledger.requirements))
        )
        assert relation_hosts(v5_ledger, v5_verdicts, [v5_cnt, v5_rel, v5_cloth]) == {}
        v5_plan = placement_proposal_groups(
            ledger=v5_ledger,
            verdicts=v5_verdicts,
            proposals={v5_cnt: add("oranges")},
            policy=policy,
            limits=limits,
        )
        assert not v5_plan.failures and len(v5_plan.groups) == 1
        assert v5_plan.groups[0].relation is None
        assert v5_cloth in v5_plan.groups[0].visible_keep_indices

        # Spanless NEGATIVE (source=(None, None)) also negates the relation.
        v5_neg = v5_by[("do not place them", RequirementKind.NEGATIVE)]
        spanless_reqs = tuple(
            r.model_copy(
                update={"source": r.source.model_copy(update={"start": None, "end": None})}
            )
            if i == v5_neg
            else r
            for i, r in enumerate(v5_ledger.requirements)
        )
        spanless_ledger = v5_ledger.model_copy(update={"requirements": spanless_reqs})
        assert relation_hosts(spanless_ledger, v5_verdicts, [v5_cnt, v5_rel, v5_cloth]) == {}
        sl_plan = placement_proposal_groups(
            ledger=spanless_ledger,
            verdicts=v5_verdicts,
            proposals={v5_cnt: add("oranges")},
            policy=policy,
            limits=limits,
        )
        assert not sl_plan.failures and sl_plan.groups[0].relation is None

    # 2. NEGATIVE.depends_on naming the relation directly (with/without spans) vs subject+anchor
    # on ternary.
    base_prompt = "Add three oranges, do not place them on the tablecloth beside the candle."
    base_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", do not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": " beside",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "candle",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "beside the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place them",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth beside the candle",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place them ",
            "right_context": ".",
            "depends_on": [0, 2, 3],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    tern_nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}]
    tern_ledger = _v6_edit_ledger(base_prompt, base_rows, non_visual=tern_nv)
    t_by = {(r.text, r.kind): idx for idx, r in enumerate(tern_ledger.requirements)}
    t_cnt = t_by[("three oranges", RequirementKind.COUNT)]
    t_cloth = t_by[("tablecloth", RequirementKind.ENTITY)]
    t_neg = t_by[("do not place them", RequirementKind.NEGATIVE)]
    t_rel = t_by[("on the tablecloth beside the candle", RequirementKind.RELATION)]
    t_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == t_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == t_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(tern_ledger.requirements))
    )
    assert relation_hosts(tern_ledger, t_verdicts, [t_cnt, t_rel, t_cloth]) == {}
    t_plan = placement_proposal_groups(
        ledger=tern_ledger,
        verdicts=t_verdicts,
        proposals={t_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not t_plan.failures and t_plan.groups[0].relation is None

    # NEGATIVE.depends_on naming the relation ID directly (with/without spans, untyped v3).
    rel_id = tern_ledger.requirements[t_rel].id
    direct_reqs = tuple(
        r.model_copy(
            update={
                "depends_on": (rel_id,),
                "negative_target": None,
                "source": r.source.model_copy(update={"start": None, "end": None}),
            }
        )
        if i == t_neg
        else r
        for i, r in enumerate(tern_ledger.requirements)
    )
    direct_ledger = tern_ledger.model_copy(update={"requirements": direct_reqs})
    assert relation_hosts(direct_ledger, t_verdicts, [t_cnt, t_rel, t_cloth]) == {}
    direct_plan = placement_proposal_groups(
        ledger=direct_ledger,
        verdicts=t_verdicts,
        proposals={t_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not direct_plan.failures and direct_plan.groups[0].relation is None

    # 3. negative_target naming an ENTITY ("tablecloth") excludes any relation depending on it,
    # even when negative_carrier_ids() does not fold it; off / non-ok language_fields fail closed.
    cloth_id = tern_ledger.requirements[t_cloth].id
    ent_target_reqs = tuple(
        r.model_copy(update={"negative_target": cloth_id, "depends_on": (cloth_id,)})
        if i == t_neg
        else r
        for i, r in enumerate(tern_ledger.requirements)
    )
    ent_target_ledger = tern_ledger.model_copy(update={"requirements": ent_target_reqs})
    assert cloth_id not in ent_target_ledger.negative_carrier_ids()
    assert relation_hosts(ent_target_ledger, t_verdicts, [t_cnt, t_rel, t_cloth]) == {}
    ent_plan = placement_proposal_groups(
        ledger=ent_target_ledger,
        verdicts=t_verdicts,
        proposals={t_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not ent_plan.failures and ent_plan.groups[0].relation is None
    assert t_cloth in ent_plan.groups[0].visible_keep_indices

    # 4. Subject-only count predicate negative ("no more than 3"), anchor-only attribute negative
    # ("not dirty"), and non-contained negative_target="text" ("no text 'SALE'") keep hosts!
    pos_prompt = "Add no more than 3 oranges on the sign, not dirty, no text 'SALE'."
    pos_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "3 ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "3 oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "than ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "3",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "no more than",
            "kind": "negative",
            "atomic": True,
            "change_kind": "count",
            "role": "negative",
            "left_context": "Add ",
            "right_context": " 3 oranges",
            "depends_on": [0],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "no",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "sign",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the sign",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ", not",
            "depends_on": [0, 3],
            "relation_type": "on",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "not dirty",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "sign, ",
            "right_context": ", no text",
            "depends_on": [3],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "no text 'SALE'",
            "kind": "negative",
            "atomic": True,
            "change_kind": "text",
            "role": "negative",
            "left_context": "dirty, ",
            "right_context": ".",
            "depends_on": [0, 3],
            "negative_target": "text",
            "requested_edit": False,
            "negation_quote": "no",
            "polarity": "negative",
        },
    ]
    pos_nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " no more"}]
    pos_ledger = _v6_edit_ledger(pos_prompt, pos_rows, non_visual=pos_nv)
    pos_by = {(r.text, r.kind): idx for idx, r in enumerate(pos_ledger.requirements)}
    pos_cnt = pos_by[("3 oranges", RequirementKind.COUNT)]
    pos_sign = pos_by[("sign", RequirementKind.ENTITY)]
    pos_rel = pos_by[("on the sign", RequirementKind.RELATION)]
    pos_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == pos_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == pos_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(pos_ledger.requirements))
    )
    pos_plan = placement_proposal_groups(
        ledger=pos_ledger,
        verdicts=pos_verdicts,
        proposals={pos_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not pos_plan.failures and len(pos_plan.groups) == 1
    assert (pos_plan.groups[0].relation, pos_plan.groups[0].anchor_name) == ("on", "sign")
    assert pos_plan.groups[0].anchor_id == pos_ledger.requirements[pos_sign].id

    # off mode (language_fields=None) and refused/unknown/absent/mixed language_fields fail closed
    # with RELATION_UNESTABLISHED rather than dropping a SATISFIED relation.
    off_ledger = pos_ledger.model_copy(update={"language_fields": None})
    assert relation_hosts(off_ledger, pos_verdicts, [pos_cnt, pos_rel, pos_sign]) == {}
    off_plan = placement_proposal_groups(
        ledger=off_ledger,
        verdicts=pos_verdicts,
        proposals={pos_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not off_plan.groups
    assert set(off_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}

    assert pos_ledger.language_fields is not None
    rel_req = pos_ledger.requirements[pos_rel]
    unknown_items = tuple(
        item.model_copy(update={"polarity": "unknown", "status": "unknown", "relation": None})
        if item.start == rel_req.source.start and item.end == rel_req.source.end
        else item
        for item in pos_ledger.language_fields.items
    )
    unknown_ledger = pos_ledger.model_copy(
        update={
            "language_fields": pos_ledger.language_fields.model_copy(
                update={"items": unknown_items}
            )
        }
    )
    assert relation_hosts(unknown_ledger, pos_verdicts, [pos_cnt, pos_rel, pos_sign]) == {}
    unk_plan = placement_proposal_groups(
        ledger=unknown_ledger,
        verdicts=pos_verdicts,
        proposals={pos_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not unk_plan.groups
    assert set(unk_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}

    # Span-contained RELATION inside negative_target="text" IS negated.
    txt_prompt = "Add three oranges on the tablecloth, no text 'HELLO'."
    txt_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", no",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ", no",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "no text 'HELLO'",
            "kind": "negative",
            "atomic": True,
            "change_kind": "text",
            "role": "negative",
            "left_context": "tablecloth, ",
            "right_context": ".",
            "depends_on": [0, 2],
            "negative_target": "text",
            "requested_edit": False,
            "negation_quote": "no",
            "polarity": "negative",
        },
    ]
    txt_base = _v6_edit_ledger(txt_prompt, txt_rows, non_visual=tern_nv)
    txt_by = {(r.text, r.kind): idx for idx, r in enumerate(txt_base.requirements)}
    txt_rel = txt_by[("on the tablecloth", RequirementKind.RELATION)]
    txt_neg = txt_by[("no text 'HELLO'", RequirementKind.NEGATIVE)]
    rel_span = txt_base.requirements[txt_rel].source
    txt_ledger = txt_base.model_copy(
        update={
            "requirements": tuple(
                r.model_copy(
                    update={
                        "source": r.source.model_copy(
                            update={"start": rel_span.start, "end": rel_span.end}
                        )
                    }
                )
                if i == txt_neg
                else r
                for i, r in enumerate(txt_base.requirements)
            )
        }
    )
    txt_cnt = txt_by[("three oranges", RequirementKind.COUNT)]
    txt_cloth = txt_by[("tablecloth", RequirementKind.ENTITY)]
    txt_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == txt_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == txt_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(txt_ledger.requirements))
    )
    txt_plan = placement_proposal_groups(
        ledger=txt_ledger,
        verdicts=txt_verdicts,
        proposals={txt_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not txt_plan.failures and txt_plan.groups[0].relation is None
    assert txt_cloth in txt_plan.groups[0].visible_keep_indices


def test_r2_f2_class_sweep_multi_subject_and_multi_relation_groups() -> None:
    """R2-F2 (P2): cross-subject single-entity RELATION merges fail closed with TARGET_AMBIGUOUS."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    policy = approved(placement_approval="review_required")

    prompt = "Add a candle on the plate, and add an orange to the plate."
    rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "candle",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", and add",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "candle ",
            "right_context": ", and add",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "add an ",
            "right_context": " to the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [3, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
    ]
    nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " candle"},
        {
            "segment": 0,
            "excerpt": ", and add an",
            "left_context": "plate",
            "right_context": " orange",
        },
    ]
    ledger = _v6_edit_ledger(prompt, rows, non_visual=nv, stage_count_review=False)
    by = {(r.text, r.kind): idx for idx, r in enumerate(ledger.requirements)}
    candle_i = by[("candle", RequirementKind.ENTITY)]
    plate_i = by[("plate", RequirementKind.ENTITY)]
    rel_candle_i = by[("on the plate", RequirementKind.RELATION)]
    orange_i = by[("orange", RequirementKind.ENTITY)]
    rel_orange_i = by[("to the plate", RequirementKind.RELATION)]

    # 1. Two different added subjects sharing one anchor: orange + candle's relation merged.
    verdicts_merged = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {rel_candle_i, orange_i, rel_orange_i}
            else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE if i in {candle_i, plate_i} else ObservationType.NOT_OBSERVED,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    merged_proposals = {
        rel_candle_i: add("orange"),
        orange_i: add("orange"),
        rel_orange_i: add("orange"),
    }
    merged_plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_merged,
        proposals=merged_proposals,
        policy=policy,
        limits=limits,
    )
    assert not merged_plan.groups
    assert set(merged_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}

    # End-to-end execution path routes to REVIEW (never authorizes 1-orange edit covering candle).
    exec_plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts_merged,
        proposals=merged_proposals,
        policy=approved(),
        limits=limits,
    )
    assert not exec_plan.groups
    assert set(exec_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    assembled = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts_merged,
        proposals=merged_proposals,
        placements=PlacementOutcome(failures=exec_plan.failures),
        original_prompt=prompt,
    )
    assert assembled["recommendation"] == Recommendation.REVIEW.value
    audit_plan = validate_plan(assembled, prompt)
    recon = reconcile_audit_plan(ledger, audit_plan)
    assert recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not recon.edit_authorized

    # 2. Relation-only rows for two subjects (both ENTITY rows SATISFIED) -> TARGET_AMBIGUOUS.
    rel_only_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {rel_candle_i, rel_orange_i}
            else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Seen.",
        )
        for i in range(len(ledger.requirements))
    )
    rel_only_plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=rel_only_verdicts,
        proposals={rel_candle_i: add("orange"), rel_orange_i: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not rel_only_plan.groups
    assert set(rel_only_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}

    # Separating subjects cleanly under distinct targets works when 2 kinds are allowed.
    two_kind_limits = replace(limits, automatic=False, max_placements_per_audit=2)
    sep_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.SATISFIED if i == plate_i else RequirementStatus.VIOLATED,
            ObservationType.VISIBLE if i == plate_i else ObservationType.NOT_OBSERVED,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    sep_plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=sep_verdicts,
        proposals={
            candle_i: add("candle"),
            rel_candle_i: add("candle"),
            orange_i: add("orange"),
            rel_orange_i: add("orange"),
        },
        policy=policy,
        limits=two_kind_limits,
    )
    assert not sep_plan.failures and len(sep_plan.groups) == 2
    assert {g.target: g.anchor_id for g in sep_plan.groups} == {
        "candle": ledger.requirements[plate_i].id,
        "orange": ledger.requirements[plate_i].id,
    }

    # 3. Same subject with two conflicting relations fails closed (RELATION_UNESTABLISHED);
    # same subject with two identical (relation, anchor) rows binds the single host.
    conflict_prompt = "Add an orange on the plate and below the lamp."
    conflict_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": " and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": " and",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "lamp",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "below the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "below the lamp",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "and ",
            "right_context": ".",
            "depends_on": [0, 3],
            "relation_type": "below",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
    ]
    c_nv = [{"segment": 0, "excerpt": "Add an", "left_context": "", "right_context": " orange"}]
    c_ledger = _v6_edit_ledger(
        conflict_prompt, conflict_rows, non_visual=c_nv, stage_count_review=False
    )
    c_by = {(r.text, r.kind): idx for idx, r in enumerate(c_ledger.requirements)}
    c_orange = c_by[("orange", RequirementKind.ENTITY)]
    c_rel1 = c_by[("on the plate", RequirementKind.RELATION)]
    c_rel2 = c_by[("below the lamp", RequirementKind.RELATION)]
    c_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {c_orange, c_rel1, c_rel2}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED
            if i in {c_orange, c_rel1, c_rel2}
            else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(c_ledger.requirements))
    )
    c_plan = placement_proposal_groups(
        ledger=c_ledger,
        verdicts=c_verdicts,
        proposals={c_orange: add("orange"), c_rel1: add("orange"), c_rel2: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not c_plan.groups
    assert set(c_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}

    dup_rel_prompt = "Add an orange on the plate, put it to the plate."
    dup_rel_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", put",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ", put",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "put it ",
            "right_context": ".",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
    ]
    d_nv = [
        {"segment": 0, "excerpt": "Add an", "left_context": "", "right_context": " orange"},
        {"segment": 0, "excerpt": ", put it", "left_context": "plate", "right_context": " to the"},
    ]
    d_ledger = _v6_edit_ledger(
        dup_rel_prompt, dup_rel_rows, non_visual=d_nv, stage_count_review=False
    )
    d_by = {(r.text, r.kind): idx for idx, r in enumerate(d_ledger.requirements)}
    d_orange = d_by[("orange", RequirementKind.ENTITY)]
    d_plate = d_by[("plate", RequirementKind.ENTITY)]
    d_rel1 = d_by[("on the plate", RequirementKind.RELATION)]
    d_rel2 = d_by[("to the plate", RequirementKind.RELATION)]
    d_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {d_orange, d_rel1, d_rel2}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED
            if i in {d_orange, d_rel1, d_rel2}
            else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(d_ledger.requirements))
    )
    d_plan = placement_proposal_groups(
        ledger=d_ledger,
        verdicts=d_verdicts,
        proposals={d_orange: add("orange"), d_rel1: add("orange"), d_rel2: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not d_plan.failures and len(d_plan.groups) == 1
    assert (d_plan.groups[0].relation, d_plan.groups[0].anchor_name) == ("on", "plate")
    assert d_plan.groups[0].anchor_id == d_ledger.requirements[d_plate].id


def test_r3_f1_predicate_negative_with_attribute_event_or_count_negates_relation() -> None:
    """R3-F1 (P1): ATTRIBUTE/EVENT/COUNT inside a NEGATIVE span or depends_on never disables
    predicate negation for a disjoint RELATION sharing the same entities."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True, max_occlusion_fraction=0.2)
    policy = approved(placement_approval="review_required")

    # 1. ATTRIBUTE "red" inside NEGATIVE "do not place red ones" + disjoint "on the tablecloth".
    attr_prompt = "Add three oranges, do not place red ones on the tablecloth."
    attr_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", do not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place red ones",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place ",
            "right_context": " ones",
            "depends_on": [0],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "red ones ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}]
    attr_ledger = _v6_edit_ledger(attr_prompt, attr_rows, non_visual=nv)
    assert attr_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    a_by = {(r.text, r.kind): idx for idx, r in enumerate(attr_ledger.requirements)}
    a_cnt = a_by[("three oranges", RequirementKind.COUNT)]
    a_cloth = a_by[("tablecloth", RequirementKind.ENTITY)]
    a_red = a_by[("red", RequirementKind.ATTRIBUTE)]
    a_neg = a_by[("do not place red ones", RequirementKind.NEGATIVE)]
    a_rel = a_by[("on the tablecloth", RequirementKind.RELATION)]
    a_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == a_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in {a_cnt, a_red} else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(attr_ledger.requirements))
    )
    assert relation_hosts(attr_ledger, a_verdicts, [a_cnt, a_rel, a_cloth]) == {}
    attr_plan = placement_proposal_groups(
        ledger=attr_ledger,
        verdicts=a_verdicts,
        proposals={a_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not attr_plan.failures and len(attr_plan.groups) == 1
    (a_group,) = attr_plan.groups
    assert a_group.relation is None and a_group.anchor_name is None and a_group.anchor_id is None
    assert a_cloth in a_group.keep_indices and a_cloth in a_group.visible_keep_indices

    cloth_box = [100, 400, 900, 950]
    inside_cloth = [[150, 500, 320, 700], [380, 500, 550, 700], [610, 500, 780, 700]]
    keep_payload = {
        f"k{pos}": {
            "item": attr_ledger.requirements[idx].text,
            "boxes": [cloth_box] if idx == a_cloth else [],
        }
        for pos, idx in enumerate(a_group.keep_indices)
    }
    bad_reply = {
        "object": "oranges",
        "count_form": "delta",
        "count_value": 3,
        "count_span": "three oranges",
        "existing_boxes": [],
        "visible_count": 0,
        "keep": keep_payload,
        "scene_objects": [],
        "forbidden_conflict": "none",
        "new_boxes": inside_cloth,
        "status": "proposed",
    }
    bad_dec = validate_placement(
        attr_ledger,
        a_group,
        parse_placement_reply(attr_ledger, a_group, limits, bad_reply),
        limits,
        original_prompt=attr_prompt,
        count_verdicts=(
            PromptCountVerdict(
                attr_ledger.original_prompt_sha256,
                (attr_ledger.requirements[a_by[("oranges", RequirementKind.ENTITY)]].id,),
                "added",
                "single",
                3,
                None,
                (4, 9),
                (10, 17),
            ),
        ),
    )
    assert bad_dec.code is PlacementCode.TOUCHES_PROTECTED

    # Sibling form: ATTRIBUTE ID also listed in NEGATIVE.depends_on (both binary & ternary).
    red_id = attr_ledger.requirements[a_red].id
    neg_dep_reqs = tuple(
        r.model_copy(update={"depends_on": (*r.depends_on, red_id)}) if i == a_neg else r
        for i, r in enumerate(attr_ledger.requirements)
    )
    neg_dep_ledger = attr_ledger.model_copy(update={"requirements": neg_dep_reqs})
    assert relation_hosts(neg_dep_ledger, a_verdicts, [a_cnt, a_rel, a_cloth]) == {}
    nd_plan = placement_proposal_groups(
        ledger=neg_dep_ledger,
        verdicts=a_verdicts,
        proposals={a_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not nd_plan.failures and nd_plan.groups[0].relation is None

    # 2. EVENT "place" inside NEGATIVE "do not place them" + disjoint "on the tablecloth".
    ev_prompt = "Add three oranges, do not place them on the tablecloth."
    ev_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", do not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place them",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "place",
            "kind": "event",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "do not ",
            "right_context": " them",
            "depends_on": [0, 2],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place them ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    ev_ledger = _v6_edit_ledger(ev_prompt, ev_rows, non_visual=nv)
    assert ev_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    e_by = {(r.text, r.kind): idx for idx, r in enumerate(ev_ledger.requirements)}
    e_cnt = e_by[("three oranges", RequirementKind.COUNT)]
    e_cloth = e_by[("tablecloth", RequirementKind.ENTITY)]
    e_rel = e_by[("on the tablecloth", RequirementKind.RELATION)]
    e_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == e_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == e_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(ev_ledger.requirements))
    )
    assert relation_hosts(ev_ledger, e_verdicts, [e_cnt, e_rel, e_cloth]) == {}
    ev_plan = placement_proposal_groups(
        ledger=ev_ledger,
        verdicts=e_verdicts,
        proposals={e_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not ev_plan.failures and ev_plan.groups[0].relation is None
    assert e_cloth in ev_plan.groups[0].visible_keep_indices

    # 3. COUNT inside NEGATIVE + ternary RELATION sharing {oranges, tablecloth} also negates;
    # while NEGATIVE containing BOTH ATTRIBUTE and RELATION still scopes away from positive sibling.
    cnt_prompt = "Add three oranges, do not place two ones on the tablecloth beside the candle."
    cnt_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": ", do not",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "tablecloth",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": " beside",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "candle",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "beside the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place two ones",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "oranges, ",
            "right_context": " on the",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "two ones",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "place ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 2,
            "count_unit": "single",
            "count_quote": "two",
            "count_noun_quote": "ones",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the tablecloth beside the candle",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "two ones ",
            "right_context": ".",
            "depends_on": [0, 2, 3],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    cnt_ledger = _v6_edit_ledger(cnt_prompt, cnt_rows, non_visual=nv)
    assert cnt_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    c_by = {(r.text, r.kind): idx for idx, r in enumerate(cnt_ledger.requirements)}
    c_cnt = c_by[("three oranges", RequirementKind.COUNT)]
    c_two = c_by[("two ones", RequirementKind.COUNT)]
    c_cloth = c_by[("tablecloth", RequirementKind.ENTITY)]
    c_rel = c_by[("on the tablecloth beside the candle", RequirementKind.RELATION)]
    c_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == c_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in {c_cnt, c_two} else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(cnt_ledger.requirements))
    )
    assert relation_hosts(cnt_ledger, c_verdicts, [c_cnt, c_rel, c_cloth]) == {}
    cnt_plan = placement_proposal_groups(
        ledger=cnt_ledger,
        verdicts=c_verdicts,
        proposals={c_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not cnt_plan.failures and cnt_plan.groups[0].relation is None

    # NEGATIVE with both ATTRIBUTE and RELATION ("not below the red table") keeps "on the table".
    both_prompt = "Add three oranges on the table, not below the red table."
    both_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "table",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the table",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ", not",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "not below the red table",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "table, ",
            "right_context": ".",
            "depends_on": [0, 2],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "below the ",
            "right_context": " table",
            "depends_on": [2],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "below the red table",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "not ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "below",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    both_ledger = _v6_edit_ledger(both_prompt, both_rows, non_visual=nv)
    b_by = {(r.text, r.kind): idx for idx, r in enumerate(both_ledger.requirements)}
    b_cnt = b_by[("three oranges", RequirementKind.COUNT)]
    b_red = b_by[("red", RequirementKind.ATTRIBUTE)]
    b_table = b_by[("table", RequirementKind.ENTITY)]
    b_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == b_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in {b_cnt, b_red} else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(both_ledger.requirements))
    )
    both_plan = placement_proposal_groups(
        ledger=both_ledger,
        verdicts=b_verdicts,
        proposals={b_cnt: add("oranges")},
        policy=policy,
        limits=limits,
    )
    assert not both_plan.failures and len(both_plan.groups) == 1
    assert (both_plan.groups[0].relation, both_plan.groups[0].anchor_name) == ("on", "table")
    assert both_plan.groups[0].anchor_id == both_ledger.requirements[b_table].id


def test_r3_f2_non_negative_broken_language_fields_fail_closed_relation_unestablished() -> None:
    """R3-F2 (P2): non-negative refused/unknown/absent/mixed language_fields on a SATISFIED
    RELATION fail closed with RELATION_UNESTABLISHED (never drop the host constraint)."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    policy = approved(placement_approval="review_required")

    prompt = "Add an orange on the plate."
    rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
    ]
    nv = [{"segment": 0, "excerpt": "Add an", "left_context": "", "right_context": " orange"}]
    base_ledger = _v6_edit_ledger(prompt, rows, non_visual=nv, stage_count_review=False)
    by = {(r.text, r.kind): idx for idx, r in enumerate(base_ledger.requirements)}
    orange_i = by[("orange", RequirementKind.ENTITY)]
    plate_i = by[("plate", RequirementKind.ENTITY)]
    rel_i = by[("on the plate", RequirementKind.RELATION)]
    verdicts_sat_rel = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == orange_i else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == orange_i else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(base_ledger.requirements))
    )
    proposals = {orange_i: add("orange")}
    assert base_ledger.language_fields is not None
    rel_req = base_ledger.requirements[rel_i]

    states: list[tuple[str, dict[str, Any]]] = [
        (
            "refused",
            {
                "status": "refused",
                "reasons": ("relation_anchor_not_located",),
                "polarity": "affirmative",
                "relation": None,
            },
        ),
        ("unknown", {"status": "unknown", "polarity": "unknown", "relation": None}),
        ("absent", {"status": "absent", "polarity": None, "relation": None}),
        ("mixed", {"status": "mixed", "polarity": "mixed", "relation": None}),
        # Stale relation record on model_copy must also stay unread and fail closed.
        (
            "refused_stale_rel",
            {
                "status": "refused",
                "reasons": ("relation_anchor_not_located",),
                "polarity": "affirmative",
            },
        ),
    ]
    for _label, updates in states:
        items = tuple(
            item.model_copy(update=updates)
            if item.start == rel_req.source.start and item.end == rel_req.source.end
            else item
            for item in base_ledger.language_fields.items
        )
        broken_ledger = base_ledger.model_copy(
            update={
                "language_fields": base_ledger.language_fields.model_copy(update={"items": items})
            }
        )
        assert relation_hosts(broken_ledger, verdicts_sat_rel, [orange_i, rel_i, plate_i]) == {}
        prop_plan = placement_proposal_groups(
            ledger=broken_ledger,
            verdicts=verdicts_sat_rel,
            proposals=proposals,
            policy=policy,
            limits=limits,
        )
        assert not prop_plan.groups
        assert set(prop_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}
        exec_plan = placement_groups(
            ledger=broken_ledger,
            verdicts=verdicts_sat_rel,
            proposals=proposals,
            policy=approved(),
            limits=limits,
        )
        assert not exec_plan.groups
        assert set(exec_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}
        assembled = assemble_audit_plan(
            ledger=broken_ledger,
            verdicts=verdicts_sat_rel,
            proposals=proposals,
            placements=PlacementOutcome(failures=exec_plan.failures),
            original_prompt=prompt,
        )
        assert assembled["recommendation"] == Recommendation.REVIEW.value
        audit_plan = validate_plan(assembled, prompt)
        recon = reconcile_audit_plan(broken_ledger, audit_plan)
        assert recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not recon.edit_authorized

    # Also test real evaluate_fields / attach_language_record output for refused, unknown,
    # and mixed polarity, plus v6 generation mode.
    for real_rel_patch in (
        {"polarity": "affirmative", "negation_quote": "on"},  # quote_beside_affirmative -> refused
        {"polarity": "unknown"},
        {"polarity": "mixed", "negation_quote": "on"},
    ):
        real_rows = [
            rows[0],
            rows[1],
            {
                "segment": 0,
                "excerpt": "on the plate",
                "kind": "relation",
                "atomic": True,
                "change_kind": "object_add",
                "role": "final",
                "left_context": "orange ",
                "right_context": ".",
                "depends_on": [0, 1],
                "relation_type": "on",
                "relation_anchor": 1,
                **real_rel_patch,
            },
        ]
        real_ledger = _v6_edit_ledger(prompt, real_rows, non_visual=nv, stage_count_review=False)
        assert relation_hosts(real_ledger, verdicts_sat_rel, [orange_i, rel_i, plate_i]) == {}
        real_plan = placement_proposal_groups(
            ledger=real_ledger,
            verdicts=verdicts_sat_rel,
            proposals=proposals,
            policy=policy,
            limits=limits,
        )
        assert not real_plan.groups
        assert set(real_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}

    gen_prompt = "Generate an orange on the plate."
    gen_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "unknown",
        },
    ]
    gen_nv = [
        {"segment": 0, "excerpt": "Generate an", "left_context": "", "right_context": " orange"}
    ]
    gen_ledger = _v6_edit_ledger(
        gen_prompt, gen_rows, non_visual=gen_nv, stage_count_review=False, edit_instruction=False
    )
    gen_by = {(r.text, r.kind): idx for idx, r in enumerate(gen_ledger.requirements)}
    gen_orange = gen_by[("orange", RequirementKind.ENTITY)]
    gen_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == gen_orange else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == gen_orange else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    gen_plan = placement_proposal_groups(
        ledger=gen_ledger,
        verdicts=gen_verdicts,
        proposals={gen_orange: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not gen_plan.groups
    assert set(gen_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}


def test_r3_f3_ternary_and_multi_ternary_cross_subject_merges_fail_closed() -> None:
    """R3-F3 (P2): ternary/multi-subject RELATION rows participate in TARGET_AMBIGUOUS checks."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    policy = approved(placement_approval="review_required")

    # 1. Edit: [bowl, ternary_rel([orange, plate, candle])] fails closed with TARGET_AMBIGUOUS.
    prompt = "Add a bowl, add a candle, and add an orange on the plate beside the candle."
    rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": ", add",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "candle",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "add a ",
            "right_context": ", and add",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "add an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": " beside",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate beside the candle",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [2, 3, 1],
            "relation_type": "on",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
    ]
    nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " bowl"},
        {"segment": 0, "excerpt": ", add a", "left_context": "bowl", "right_context": " candle"},
        {
            "segment": 0,
            "excerpt": ", and add an",
            "left_context": "candle",
            "right_context": " orange",
        },
    ]
    ledger = _v6_edit_ledger(prompt, rows, non_visual=nv, stage_count_review=False)
    by = {(r.text, r.kind): idx for idx, r in enumerate(ledger.requirements)}
    bowl_i = by[("bowl", RequirementKind.ENTITY)]
    candle_i = by[("candle", RequirementKind.ENTITY)]
    orange_i = by[("orange", RequirementKind.ENTITY)]
    plate_i = by[("plate", RequirementKind.ENTITY)]
    rel_i = by[("on the plate beside the candle", RequirementKind.RELATION)]
    verdicts_bowl = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {bowl_i, rel_i} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == bowl_i else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    proposals_bowl = {bowl_i: add("bowl"), rel_i: add("bowl")}
    prop_plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_bowl,
        proposals=proposals_bowl,
        policy=policy,
        limits=limits,
    )
    assert not prop_plan.groups
    assert set(prop_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    exec_plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts_bowl,
        proposals=proposals_bowl,
        policy=approved(),
        limits=limits,
    )
    assert not exec_plan.groups
    assert set(exec_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    assembled = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts_bowl,
        proposals=proposals_bowl,
        placements=PlacementOutcome(failures=exec_plan.failures),
        original_prompt=prompt,
    )
    assert assembled["recommendation"] == Recommendation.REVIEW.value
    audit_plan = validate_plan(assembled, prompt)
    recon = reconcile_audit_plan(ledger, audit_plan)
    assert recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not recon.edit_authorized

    # Unseen host or relation="other" retains RELATION_UNESTABLISHED / RELATION_UNSUPPORTED order.
    verdicts_unseen_host = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {bowl_i, rel_i, plate_i}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in {bowl_i, plate_i} else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    unseen_plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts_unseen_host,
        proposals={**proposals_bowl, plate_i: add("bowl")},
        policy=policy,
        limits=limits,
    )
    assert not unseen_plan.groups
    assert set(unseen_plan.failures.values()) == {PlacementCode.RELATION_UNESTABLISHED}

    assert ledger.language_fields is not None
    other_items = tuple(
        item.model_copy(update={"relation": item.relation.model_copy(update={"relation": "other"})})
        if item.relation is not None
        else item
        for item in ledger.language_fields.items
    )
    other_ledger = ledger.model_copy(
        update={"language_fields": ledger.language_fields.model_copy(update={"items": other_items})}
    )
    other_plan = placement_proposal_groups(
        ledger=other_ledger,
        verdicts=verdicts_bowl,
        proposals=proposals_bowl,
        policy=policy,
        limits=limits,
    )
    assert not other_plan.groups
    assert set(other_plan.failures.values()) == {PlacementCode.RELATION_UNSUPPORTED}

    # Single ternary RELATION alone (F1-S2) remains valid and keeps candle/orange protected.
    f1_s2_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == rel_i else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(ledger.requirements))
    )
    f1_s2_plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=f1_s2_verdicts,
        proposals={rel_i: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not f1_s2_plan.failures and len(f1_s2_plan.groups) == 1
    assert candle_i in f1_s2_plan.groups[0].keep_indices
    assert orange_i in f1_s2_plan.groups[0].keep_indices

    # 2. v6 generation: [bowl, ternary_rel([orange, plate, candle])] -> TARGET_AMBIGUOUS.
    gen_prompt = "Generate a bowl, a candle, and an orange on the plate beside the candle."
    gen_rows = [{**r, "change_kind": "attribute"} for r in rows]
    gen_rows[0]["left_context"] = "Generate a "
    gen_rows[0]["right_context"] = ", a"
    gen_rows[1]["left_context"] = "bowl, a "
    gen_rows[1]["right_context"] = ", and"
    gen_rows[2]["left_context"] = "and an "
    gen_nv = [{"segment": 0, "excerpt": "Generate a", "left_context": "", "right_context": " bowl"}]
    gen_ledger = _v6_edit_ledger(
        gen_prompt, gen_rows, non_visual=gen_nv, stage_count_review=False, edit_instruction=False
    )
    gen_by = {(r.text, r.kind): idx for idx, r in enumerate(gen_ledger.requirements)}
    gen_bowl = gen_by[("bowl", RequirementKind.ENTITY)]
    gen_rel = gen_by[("on the plate beside the candle", RequirementKind.RELATION)]
    gen_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {gen_bowl, gen_rel} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == gen_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    gen_plan = placement_proposal_groups(
        ledger=gen_ledger,
        verdicts=gen_verdicts,
        proposals={gen_bowl: add("bowl"), gen_rel: add("bowl")},
        policy=policy,
        limits=limits,
    )
    assert not gen_plan.groups
    assert set(gen_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}

    # 3. Two distinct ternary RELATIONs sharing plate (disjoint or shared bystander).
    two_prompt = (
        "Add a candle, add a cherry, add an orange on the plate beside the candle, "
        "and add a pear to the plate beside the cherry."
    )
    two_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "candle",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": ", add a cherry",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "cherry",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "add a ",
            "right_context": ", add an orange",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "add an ",
            "right_context": " on the plate",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": " beside the candle",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate beside the candle",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ", and add",
            "depends_on": [2, 3, 0],
            "relation_type": "on",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "pear",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "and add a ",
            "right_context": " to the plate",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate beside the cherry",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "pear ",
            "right_context": ".",
            "depends_on": [5, 3, 1],
            "relation_type": "on",
            "relation_anchor": 3,
            "polarity": "affirmative",
        },
    ]
    two_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " candle"},
        {"segment": 0, "excerpt": ", add a", "left_context": "candle", "right_context": " cherry"},
        {
            "segment": 0,
            "excerpt": ", add an",
            "left_context": "cherry",
            "right_context": " orange",
        },
        {
            "segment": 0,
            "excerpt": ", and add a",
            "left_context": "candle",
            "right_context": " pear",
        },
    ]
    two_ledger = _v6_edit_ledger(two_prompt, two_rows, non_visual=two_nv, stage_count_review=False)
    t_by = {(r.text, r.kind): idx for idx, r in enumerate(two_ledger.requirements)}
    t_rel1 = t_by[("on the plate beside the candle", RequirementKind.RELATION)]
    t_rel2 = t_by[("to the plate beside the cherry", RequirementKind.RELATION)]
    t_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {t_rel1, t_rel2} else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(two_ledger.requirements))
    )
    two_plan = placement_proposal_groups(
        ledger=two_ledger,
        verdicts=t_verdicts,
        proposals={t_rel1: add("orange"), t_rel2: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not two_plan.groups
    assert set(two_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}

    # Shared-bystander two-ternary merge ([orange, plate, candle] + [pear, plate, candle]).
    t_candle_id = two_ledger.requirements[t_by[("candle", RequirementKind.ENTITY)]].id
    t_cherry_id = two_ledger.requirements[t_by[("cherry", RequirementKind.ENTITY)]].id
    shared_reqs = tuple(
        r.model_copy(
            update={
                "depends_on": tuple(t_candle_id if d == t_cherry_id else d for d in r.depends_on)
            }
        )
        if i == t_rel2
        else r
        for i, r in enumerate(two_ledger.requirements)
    )
    shared_ledger = two_ledger.model_copy(update={"requirements": shared_reqs})
    shared_plan = placement_proposal_groups(
        ledger=shared_ledger,
        verdicts=t_verdicts,
        proposals={t_rel1: add("orange"), t_rel2: add("orange")},
        policy=policy,
        limits=limits,
    )
    assert not shared_plan.groups
    assert set(shared_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}


def test_r4_f1_subject_dependent_non_negative_polarity_and_negated_non_rel() -> None:
    """R4-F1 (P1): non-negative unknown/mixed/absent polarity on ATTRIBUTE/COUNT/EVENT never drops
    SATISFIED host RELATIONs; [bowl, red(unknown)] and [bowl, negated_red] fail TARGET_AMBIGUOUS.
    """
    limits = replace(LIMITS, automatic=True, ordinal_requests=True, max_occlusion_fraction=0.2)
    prop_policy = approved(placement_approval="review_required")

    # 1. ATTRIBUTE "red" with unknown/mixed/absent polarity + SATISFIED "on the plate".
    attr_prompt = "Add a red orange on the plate."
    attr_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "red ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "a ",
            "right_context": " orange",
            "depends_on": [0],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    attr_nv = [{"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " red"}]
    base_attr = _v6_edit_ledger(
        attr_prompt, attr_rows, non_visual=attr_nv, stage_count_review=False
    )
    a_by = {(r.text, r.kind): idx for idx, r in enumerate(base_attr.requirements)}
    a_red = a_by[("red", RequirementKind.ATTRIBUTE)]
    a_plate = a_by[("plate", RequirementKind.ENTITY)]
    a_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == a_red else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(base_attr.requirements))
    )
    a_proposals = {a_red: add("orange")}
    plate_box = [100, 500, 900, 950]

    assert base_attr.language_fields is not None
    red_req = base_attr.requirements[a_red]
    attr_variants: list[RequirementLedger] = [
        _v6_edit_ledger(
            attr_prompt,
            [attr_rows[0], {**attr_rows[1], "polarity": "unknown"}, attr_rows[2], attr_rows[3]],
            non_visual=attr_nv,
            stage_count_review=False,
        )
    ]
    for lf_patch in (
        {"status": "unknown", "polarity": "unknown"},
        {"status": "mixed", "polarity": "mixed"},
        {"status": "absent", "polarity": None},
    ):
        patched_items = tuple(
            item.model_copy(update=lf_patch)
            if item.start == red_req.source.start and item.end == red_req.source.end
            else item
            for item in base_attr.language_fields.items
        )
        attr_variants.append(
            base_attr.model_copy(
                update={
                    "language_fields": base_attr.language_fields.model_copy(
                        update={"items": patched_items}
                    )
                }
            )
        )

    for variant in attr_variants:
        assert variant.coverage_verdict is CoverageVerdict.TRUSTED
        assert relation_hosts(variant, a_verdicts, [a_red, a_plate]) == {a_plate: (a_red,)}
        prop_plan = placement_proposal_groups(
            ledger=variant,
            verdicts=a_verdicts,
            proposals=a_proposals,
            policy=prop_policy,
            limits=limits,
        )
        assert not prop_plan.failures and len(prop_plan.groups) == 1
        (group,) = prop_plan.groups
        assert (group.relation, group.anchor_name) == ("on", "plate")
        assert group.anchor_id == variant.requirements[a_plate].id
        keep_payload = {
            f"k{pos}": {
                "item": variant.requirements[idx].text,
                "boxes": [plate_box] if idx == a_plate else [],
            }
            for pos, idx in enumerate(group.keep_indices)
        }
        anchor_pos = group.keep_indices.index(a_plate)
        off_plate_reply = {
            "object": "orange",
            "count_form": "unquantified",
            "count_value": 1,
            "count_span": "a",
            "existing_boxes": [],
            "visible_count": 0,
            "anchor": {
                "name": "plate",
                "relation": "on",
                "keep_item": f"k{anchor_pos}",
                "box": plate_box,
            },
            "keep": keep_payload,
            "scene_objects": [],
            "new_boxes": [[100, 50, 280, 260]],
            "status": "proposed",
        }
        off_dec = validate_placement(
            variant,
            group,
            parse_placement_reply(variant, group, limits, off_plate_reply),
            limits,
            original_prompt=attr_prompt,
        )
        assert off_dec.code is PlacementCode.RELATION_UNSATISFIED
        on_plate_reply = {**off_plate_reply, "new_boxes": [[300, 520, 480, 720]]}
        on_dec = validate_placement(
            variant,
            group,
            parse_placement_reply(variant, group, limits, on_plate_reply),
            limits,
            original_prompt=attr_prompt,
        )
        assert on_dec.code is None
        outcome = finalize_placements(prop_plan, (on_dec,), limits, original_prompt=attr_prompt)
        assembled = assemble_audit_plan(
            ledger=variant,
            verdicts=a_verdicts,
            proposals=a_proposals,
            placements=outcome,
            original_prompt=attr_prompt,
        )
        assert assembled["recommendation"] == Recommendation.EDIT.value
        recon = reconcile_audit_plan(variant, validate_plan(assembled, attr_prompt))
        assert recon.outcome is ReconciliationOutcome.EDIT and recon.edit_authorized

    # 2. COUNT "three oranges" with unknown/mixed/absent polarity + SATISFIED "on the plate".
    cnt_prompt = "Add three oranges on the plate."
    cnt_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "oranges",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "three ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "three oranges",
            "kind": "count",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": " on the",
            "depends_on": [0],
            "count_basis": "added",
            "count_value": 3,
            "count_unit": "single",
            "count_quote": "three",
            "count_noun_quote": "oranges",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "oranges ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    cnt_nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"}]
    base_cnt = _v6_edit_ledger(cnt_prompt, cnt_rows, non_visual=cnt_nv)
    c_by = {(r.text, r.kind): idx for idx, r in enumerate(base_cnt.requirements)}
    c_oranges = c_by[("oranges", RequirementKind.ENTITY)]
    c_cnt = c_by[("three oranges", RequirementKind.COUNT)]
    c_plate = c_by[("plate", RequirementKind.ENTITY)]
    c_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == c_cnt else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == c_cnt else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(base_cnt.requirements))
    )
    cnt_req = base_cnt.requirements[c_cnt]
    assert base_cnt.language_fields is not None
    cnt_verdict = (
        PromptCountVerdict(
            base_cnt.original_prompt_sha256,
            (base_cnt.requirements[c_oranges].id,),
            "added",
            "single",
            3,
            None,
            (4, 9),
            (10, 17),
        ),
    )
    for lf_patch in (
        {"status": "unknown", "polarity": "unknown", "count": None},
        {"status": "mixed", "polarity": "mixed", "count": None},
        {"status": "absent", "polarity": None, "count": None},
    ):
        patched_items = tuple(
            item.model_copy(update=lf_patch)
            if item.start == cnt_req.source.start and item.end == cnt_req.source.end
            else item
            for item in base_cnt.language_fields.items
        )
        cnt_variant = base_cnt.model_copy(
            update={
                "language_fields": base_cnt.language_fields.model_copy(
                    update={"items": patched_items}
                )
            }
        )
        assert relation_hosts(cnt_variant, c_verdicts, [c_cnt, c_plate]) == {c_plate: (c_cnt,)}
        c_plan = placement_proposal_groups(
            ledger=cnt_variant,
            verdicts=c_verdicts,
            proposals={c_cnt: add("oranges")},
            policy=prop_policy,
            limits=limits,
        )
        assert not c_plan.failures and len(c_plan.groups) == 1
        (c_group,) = c_plan.groups
        assert (c_group.relation, c_group.anchor_name) == ("on", "plate")
        assert c_group.anchor_id == cnt_variant.requirements[c_plate].id
        c_keep = {
            f"k{pos}": {
                "item": cnt_variant.requirements[idx].text,
                "boxes": [plate_box] if idx == c_plate else [],
            }
            for pos, idx in enumerate(c_group.keep_indices)
        }
        c_anchor_pos = c_group.keep_indices.index(c_plate)
        c_off_reply = {
            "object": "oranges",
            "count_form": "delta",
            "count_value": 3,
            "count_span": "three oranges",
            "existing_boxes": [],
            "visible_count": 0,
            "anchor": {
                "name": "plate",
                "relation": "on",
                "keep_item": f"k{c_anchor_pos}",
                "box": plate_box,
            },
            "keep": c_keep,
            "scene_objects": [],
            "new_boxes": [[50, 50, 170, 220], [220, 50, 340, 220], [390, 50, 510, 220]],
            "status": "proposed",
        }
        c_off_dec = validate_placement(
            cnt_variant,
            c_group,
            parse_placement_reply(cnt_variant, c_group, limits, c_off_reply),
            limits,
            original_prompt=cnt_prompt,
            count_verdicts=cnt_verdict,
        )
        assert c_off_dec.code is PlacementCode.RELATION_UNSATISFIED
        # Rim-straddling boxes inside/contacting plate within max_occlusion_fraction=0.2.
        c_on_reply = {
            **c_off_reply,
            "new_boxes": [[20, 500, 210, 740], [780, 550, 970, 790], [650, 360, 840, 570]],
        }
        c_on_dec = validate_placement(
            cnt_variant,
            c_group,
            parse_placement_reply(cnt_variant, c_group, limits, c_on_reply),
            limits,
            original_prompt=cnt_prompt,
            count_verdicts=cnt_verdict,
        )
        assert c_on_dec.code is None
        c_outcome = finalize_placements(c_plan, (c_on_dec,), limits, original_prompt=cnt_prompt)
        c_assembled = assemble_audit_plan(
            ledger=cnt_variant,
            verdicts=c_verdicts,
            proposals={c_cnt: add("oranges")},
            placements=c_outcome,
            original_prompt=cnt_prompt,
            count_verdicts=cnt_verdict,
        )
        validated = PlacementPlanData.validate_payload(
            c_assembled,
            context=AuditPlanValidationContext(original_prompt=cnt_prompt, policy=approved()),
        )
        assert all(
            region.parent_region_id == "region_host_0"
            for region in validated.regions
            if region.kind is RegionKind.PLACEMENT
        )

    # 3. EVENT "Add" with unknown/mixed/absent polarity preserves SATISFIED host "on the plate".
    ev_prompt = "Add an orange on the plate."
    ev_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "Add",
            "kind": "event",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "",
            "right_context": " an",
            "depends_on": [0],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ".",
            "depends_on": [0, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
    ]
    base_ev = _v6_edit_ledger(ev_prompt, ev_rows, stage_count_review=False)
    e_by = {(r.text, r.kind): idx for idx, r in enumerate(base_ev.requirements)}
    e_add = e_by[("Add", RequirementKind.EVENT)]
    e_plate = e_by[("plate", RequirementKind.ENTITY)]
    e_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == e_add else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == e_add else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(base_ev.requirements))
    )
    ev_req = base_ev.requirements[e_add]
    assert base_ev.language_fields is not None
    for lf_patch in (
        {"status": "unknown", "polarity": "unknown"},
        {"status": "mixed", "polarity": "mixed"},
        {"status": "absent", "polarity": None},
    ):
        patched_items = tuple(
            item.model_copy(update=lf_patch)
            if item.start == ev_req.source.start and item.end == ev_req.source.end
            else item
            for item in base_ev.language_fields.items
        )
        ev_variant = base_ev.model_copy(
            update={
                "language_fields": base_ev.language_fields.model_copy(
                    update={"items": patched_items}
                )
            }
        )
        assert relation_hosts(ev_variant, e_verdicts, [e_add, e_plate]) == {e_plate: (e_add,)}
        ev_plan = placement_proposal_groups(
            ledger=ev_variant,
            verdicts=e_verdicts,
            proposals={e_add: add("orange")},
            policy=prop_policy,
            limits=limits,
        )
        assert not ev_plan.failures and len(ev_plan.groups) == 1
        assert (ev_plan.groups[0].relation, ev_plan.groups[0].anchor_name) == ("on", "plate")
        assert ev_plan.groups[0].anchor_id == ev_variant.requirements[e_plate].id

    # 4. [bowl, red(unknown/mixed/absent)] fails closed with TARGET_AMBIGUOUS.
    merge_prompt = "Add a bowl, and add a red orange."
    merge_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "red ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "add a ",
            "right_context": " orange",
            "depends_on": [1],
            "polarity": "affirmative",
        },
    ]
    merge_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " bowl"},
        {
            "segment": 0,
            "excerpt": ", and add a",
            "left_context": "bowl",
            "right_context": " red",
        },
    ]
    base_merge = _v6_edit_ledger(
        merge_prompt, merge_rows, non_visual=merge_nv, stage_count_review=False
    )
    m_by = {(r.text, r.kind): idx for idx, r in enumerate(base_merge.requirements)}
    m_bowl = m_by[("bowl", RequirementKind.ENTITY)]
    m_red = m_by[("red", RequirementKind.ATTRIBUTE)]
    m_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {m_bowl, m_red} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == m_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(base_merge.requirements))
    )
    m_proposals = {m_bowl: add("bowl"), m_red: add("bowl")}
    m_red_req = base_merge.requirements[m_red]
    assert base_merge.language_fields is not None
    for lf_patch in (
        {"status": "unknown", "polarity": "unknown"},
        {"status": "mixed", "polarity": "mixed"},
        {"status": "absent", "polarity": None},
    ):
        patched_items = tuple(
            item.model_copy(update=lf_patch)
            if item.start == m_red_req.source.start and item.end == m_red_req.source.end
            else item
            for item in base_merge.language_fields.items
        )
        m_variant = base_merge.model_copy(
            update={
                "language_fields": base_merge.language_fields.model_copy(
                    update={"items": patched_items}
                )
            }
        )
        m_prop = placement_proposal_groups(
            ledger=m_variant,
            verdicts=m_verdicts,
            proposals=m_proposals,
            policy=prop_policy,
            limits=limits,
        )
        assert not m_prop.groups
        assert set(m_prop.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
        m_exec = placement_groups(
            ledger=m_variant,
            verdicts=m_verdicts,
            proposals=m_proposals,
            policy=approved(),
            limits=limits,
        )
        assert not m_exec.groups
        assert set(m_exec.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
        m_assembled = assemble_audit_plan(
            ledger=m_variant,
            verdicts=m_verdicts,
            proposals=m_proposals,
            placements=PlacementOutcome(failures=m_exec.failures),
            original_prompt=merge_prompt,
        )
        assert m_assembled["recommendation"] == Recommendation.REVIEW.value
        m_recon = reconcile_audit_plan(m_variant, validate_plan(m_assembled, merge_prompt))
        assert m_recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not m_recon.edit_authorized

    # 5. [bowl, negated_red] (both NEGATIVE-span-contained and lf.polarity=="negative", plus
    # non-added layout dependency and [negated_red] alone) fails closed with TARGET_AMBIGUOUS,
    # while broken RELATIONs keep RELATION_UNSUPPORTED / RELATION_UNESTABLISHED precedence.
    neg_prompt = "Add a bowl, and add an orange on the plate, do not place red ones."
    neg_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "orange",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "add an ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", do not",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "orange ",
            "right_context": ", do not",
            "depends_on": [1, 2],
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "do not place red ones",
            "kind": "negative",
            "atomic": True,
            "change_kind": "attribute",
            "role": "negative",
            "left_context": "plate, ",
            "right_context": ".",
            "depends_on": [1],
            "negative_target": "predicate",
            "requested_edit": False,
            "negation_quote": "not",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "place ",
            "right_context": " ones",
            "depends_on": [1],
            "polarity": "affirmative",
        },
    ]
    neg_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " bowl"},
        {
            "segment": 0,
            "excerpt": ", and add an",
            "left_context": "bowl",
            "right_context": " orange",
        },
    ]
    neg_ledger = _v6_edit_ledger(neg_prompt, neg_rows, non_visual=neg_nv, stage_count_review=False)
    n_by = {(r.text, r.kind): idx for idx, r in enumerate(neg_ledger.requirements)}
    n_bowl = n_by[("bowl", RequirementKind.ENTITY)]
    n_plate = n_by[("plate", RequirementKind.ENTITY)]
    n_rel = n_by[("on the plate", RequirementKind.RELATION)]
    n_neg = n_by[("do not place red ones", RequirementKind.NEGATIVE)]
    n_red = n_by[("red", RequirementKind.ATTRIBUTE)]
    n_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {n_bowl, n_red} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in {n_bowl, n_neg} else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(neg_ledger.requirements))
    )
    n_verdicts_red_only = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == n_red else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == n_neg else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(neg_ledger.requirements))
    )
    n_proposals = {n_bowl: add("bowl"), n_red: add("bowl")}
    for check_ledger, check_verdicts, check_proposals in (
        (neg_ledger, n_verdicts, n_proposals),
        # Also when negated_red depends on non-added layout entity (plate) instead of orange.
        (
            neg_ledger.model_copy(
                update={
                    "requirements": tuple(
                        r.model_copy(update={"depends_on": (neg_ledger.requirements[n_plate].id,)})
                        if i == n_red
                        else r
                        for i, r in enumerate(neg_ledger.requirements)
                    )
                }
            ),
            n_verdicts,
            n_proposals,
        ),
        # Also [negated_red] proposed alone.
        (neg_ledger, n_verdicts_red_only, {n_red: add("orange")}),
    ):
        n_prop = placement_proposal_groups(
            ledger=check_ledger,
            verdicts=check_verdicts,
            proposals=check_proposals,
            policy=prop_policy,
            limits=limits,
        )
        assert not n_prop.groups
        assert set(n_prop.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
        n_exec = placement_groups(
            ledger=check_ledger,
            verdicts=check_verdicts,
            proposals=check_proposals,
            policy=approved(),
            limits=limits,
        )
        assert not n_exec.groups
        assert set(n_exec.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
        n_assembled = assemble_audit_plan(
            ledger=check_ledger,
            verdicts=check_verdicts,
            proposals=check_proposals,
            placements=PlacementOutcome(failures=n_exec.failures),
            original_prompt=neg_prompt,
        )
        assert n_assembled["recommendation"] == Recommendation.REVIEW.value
        n_recon = reconcile_audit_plan(check_ledger, validate_plan(n_assembled, neg_prompt))
        assert n_recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not n_recon.edit_authorized

    # Direct lf.polarity=="negative" on ATTRIBUTE (no NEGATIVE span) also fails TARGET_AMBIGUOUS.
    assert base_merge.language_fields is not None
    neg_lf_items = tuple(
        item.model_copy(update={"polarity": "negative"})
        if item.start == m_red_req.source.start and item.end == m_red_req.source.end
        else item
        for item in base_merge.language_fields.items
    )
    neg_lf_ledger = base_merge.model_copy(
        update={
            "language_fields": base_merge.language_fields.model_copy(update={"items": neg_lf_items})
        }
    )
    neg_lf_plan = placement_proposal_groups(
        ledger=neg_lf_ledger,
        verdicts=m_verdicts,
        proposals=m_proposals,
        policy=prop_policy,
        limits=limits,
    )
    assert not neg_lf_plan.groups
    assert set(neg_lf_plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}

    # Precedence: RELATION_UNSUPPORTED on an "other" relation inside the group wins first.
    assert neg_ledger.language_fields is not None
    other_items = tuple(
        item.model_copy(update={"relation": item.relation.model_copy(update={"relation": "other"})})
        if item.relation is not None
        else item
        for item in neg_ledger.language_fields.items
    )
    other_neg_ledger = neg_ledger.model_copy(
        update={
            "language_fields": neg_ledger.language_fields.model_copy(update={"items": other_items})
        }
    )
    other_neg_plan = placement_proposal_groups(
        ledger=other_neg_ledger,
        verdicts=n_verdicts,
        proposals={**n_proposals, n_rel: add("bowl")},
        policy=prop_policy,
        limits=limits,
    )
    assert not other_neg_plan.groups
    assert set(other_neg_plan.failures.values()) == {PlacementCode.RELATION_UNSUPPORTED}


def test_r4_f2_v6_generation_empty_rel_subjects_fail_closed() -> None:
    """R4-F2 (P2): v6 generation ledgers with empty rel_subjects (depends_on=[plate]) fail closed
    with TARGET_AMBIGUOUS on [bowl, rel([plate])] and [rel1([plate]), rel2([plate])] while
    preserving single-row synthetic v3 make_ledger fixture."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    prop_policy = approved(placement_approval="review_required")

    # 1. v6 generation [bowl, rel([plate])] -> TARGET_AMBIGUOUS (parity with edit mode).
    gen_prompt = "Generate a bowl, and an object on the plate."
    gen_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "Generate a ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "object ",
            "right_context": ".",
            "depends_on": [1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
    ]
    gen_nv = [
        {"segment": 0, "excerpt": "Generate a", "left_context": "", "right_context": " bowl"},
        {
            "segment": 0,
            "excerpt": ", and an object",
            "left_context": "bowl",
            "right_context": " on the",
        },
    ]
    gen_ledger = _v6_edit_ledger(
        gen_prompt, gen_rows, non_visual=gen_nv, stage_count_review=False, edit_instruction=False
    )
    assert gen_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    g_by = {(r.text, r.kind): idx for idx, r in enumerate(gen_ledger.requirements)}
    g_bowl = g_by[("bowl", RequirementKind.ENTITY)]
    g_rel = g_by[("on the plate", RequirementKind.RELATION)]
    g_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {g_bowl, g_rel} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == g_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    g_proposals = {g_bowl: add("bowl"), g_rel: add("bowl")}
    g_prop = placement_proposal_groups(
        ledger=gen_ledger,
        verdicts=g_verdicts,
        proposals=g_proposals,
        policy=prop_policy,
        limits=limits,
    )
    assert not g_prop.groups
    assert set(g_prop.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    g_exec = placement_groups(
        ledger=gen_ledger,
        verdicts=g_verdicts,
        proposals=g_proposals,
        policy=approved(),
        limits=limits,
    )
    assert not g_exec.groups
    assert set(g_exec.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    g_assembled = assemble_audit_plan(
        ledger=gen_ledger,
        verdicts=g_verdicts,
        proposals=g_proposals,
        placements=PlacementOutcome(failures=g_exec.failures),
        original_prompt=gen_prompt,
    )
    assert g_assembled["recommendation"] == Recommendation.REVIEW.value
    g_recon = reconcile_audit_plan(gen_ledger, validate_plan(g_assembled, gen_prompt))
    assert g_recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not g_recon.edit_authorized

    # Edit mode parity on the same topology also refuses TARGET_AMBIGUOUS.
    edit_prompt = "Add a bowl, and add an object on the plate."
    edit_rows = [
        {**gen_rows[0], "change_kind": "object_add", "left_context": "Add a "},
        {**gen_rows[1], "change_kind": "layout"},
        {**gen_rows[2], "change_kind": "object_add"},
    ]
    edit_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " bowl"},
        {
            "segment": 0,
            "excerpt": ", and add an object",
            "left_context": "bowl",
            "right_context": " on the",
        },
    ]
    edit_ledger = _v6_edit_ledger(
        edit_prompt, edit_rows, non_visual=edit_nv, stage_count_review=False, edit_instruction=True
    )
    e_prop = placement_proposal_groups(
        ledger=edit_ledger,
        verdicts=g_verdicts,
        proposals=g_proposals,
        policy=prop_policy,
        limits=limits,
    )
    assert not e_prop.groups
    assert set(e_prop.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}

    # 2. v6 generation [rel1([plate]), rel2([plate])] -> TARGET_AMBIGUOUS.
    two_rel_prompt = "Generate an object on the plate, and another to the plate."
    two_rel_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "object ",
            "right_context": ", and",
            "depends_on": [0],
            "relation_type": "on",
            "relation_anchor": 0,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "to the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "another ",
            "right_context": ".",
            "depends_on": [0],
            "relation_type": "on",
            "relation_anchor": 0,
            "polarity": "affirmative",
        },
    ]
    two_rel_nv = [
        {
            "segment": 0,
            "excerpt": "Generate an object",
            "left_context": "",
            "right_context": " on the",
        },
        {
            "segment": 0,
            "excerpt": ", and another",
            "left_context": "plate",
            "right_context": " to the",
        },
    ]
    two_rel_ledger = _v6_edit_ledger(
        two_rel_prompt,
        two_rel_rows,
        non_visual=two_rel_nv,
        stage_count_review=False,
        edit_instruction=False,
    )
    assert two_rel_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    tr_by = {(r.text, r.kind): idx for idx, r in enumerate(two_rel_ledger.requirements)}
    tr_rel1 = tr_by[("on the plate", RequirementKind.RELATION)]
    tr_rel2 = tr_by[("to the plate", RequirementKind.RELATION)]
    tr_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {tr_rel1, tr_rel2} else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(two_rel_ledger.requirements))
    )
    tr_proposals = {tr_rel1: add("bowl"), tr_rel2: add("bowl")}
    tr_prop = placement_proposal_groups(
        ledger=two_rel_ledger,
        verdicts=tr_verdicts,
        proposals=tr_proposals,
        policy=prop_policy,
        limits=limits,
    )
    assert not tr_prop.groups
    assert set(tr_prop.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    tr_exec = placement_groups(
        ledger=two_rel_ledger,
        verdicts=tr_verdicts,
        proposals=tr_proposals,
        policy=approved(),
        limits=limits,
    )
    assert not tr_exec.groups
    assert set(tr_exec.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    tr_assembled = assemble_audit_plan(
        ledger=two_rel_ledger,
        verdicts=tr_verdicts,
        proposals=tr_proposals,
        placements=PlacementOutcome(failures=tr_exec.failures),
        original_prompt=two_rel_prompt,
    )
    assert tr_assembled["recommendation"] == Recommendation.REVIEW.value
    tr_recon = reconcile_audit_plan(two_rel_ledger, validate_plan(tr_assembled, two_rel_prompt))
    assert tr_recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not tr_recon.edit_authorized

    # 3. v6 generation [unbound_attribute(depends_on=[]), rel([plate])] also fails TARGET_AMBIGUOUS.
    unbound_prompt = "Generate a red object on the plate."
    unbound_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "Generate a ",
            "right_context": " object",
            "depends_on": [],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "on the ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "object ",
            "right_context": ".",
            "depends_on": [1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
    ]
    unbound_nv = [
        {"segment": 0, "excerpt": "Generate a", "left_context": "", "right_context": " red"},
        {"segment": 0, "excerpt": "object", "left_context": "red ", "right_context": " on the"},
    ]
    unbound_ledger = _v6_edit_ledger(
        unbound_prompt,
        unbound_rows,
        non_visual=unbound_nv,
        stage_count_review=False,
        edit_instruction=False,
    )
    ub_by = {(r.text, r.kind): idx for idx, r in enumerate(unbound_ledger.requirements)}
    ub_red = ub_by[("red", RequirementKind.ATTRIBUTE)]
    ub_rel = ub_by[("on the plate", RequirementKind.RELATION)]
    ub_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {ub_red, ub_rel} else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(unbound_ledger.requirements))
    )
    ub_prop = placement_proposal_groups(
        ledger=unbound_ledger,
        verdicts=ub_verdicts,
        proposals={ub_red: add("object"), ub_rel: add("object")},
        policy=prop_policy,
        limits=limits,
    )
    assert not ub_prop.groups
    assert set(ub_prop.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}


def test_r5_f1_unbound_and_retained_dependents_fail_closed() -> None:
    """R5-F1 (P2): _SUBJECT_DEPENDENT_KINDS with empty dep_subjects (v6 gen depends_on=[] or
    v6 edit retained-only depends_on) and non-participant ENTITY rows in edit mode fail closed
    with TARGET_AMBIGUOUS instead of merging or accepting without a participant subject."""
    limits = replace(LIMITS, automatic=True, ordinal_requests=True)
    prop_policy = approved(placement_approval="review_required")

    def _assert_fails_closed(
        ledger: RequirementLedger,
        verdict_tuple: tuple[ObservationVerdict, ...],
        proposals: dict[int, EditProposal],
        prompt: str,
        expected_code: PlacementCode = PlacementCode.TARGET_AMBIGUOUS,
        *,
        expected_failure_values: set[PlacementCode] | None = None,
    ) -> None:
        expected = expected_failure_values or {expected_code}
        prop = placement_proposal_groups(
            ledger=ledger,
            verdicts=verdict_tuple,
            proposals=proposals,
            policy=prop_policy,
            limits=limits,
        )
        assert not prop.groups
        assert set(prop.failures.values()) == expected
        exe = placement_groups(
            ledger=ledger,
            verdicts=verdict_tuple,
            proposals=proposals,
            policy=approved(),
            limits=limits,
        )
        assert not exe.groups
        assert set(exe.failures.values()) == expected
        assembled = assemble_audit_plan(
            ledger=ledger,
            verdicts=verdict_tuple,
            proposals=proposals,
            placements=PlacementOutcome(failures=exe.failures),
            original_prompt=prompt,
        )
        assert assembled["recommendation"] == Recommendation.REVIEW.value
        recon = reconcile_audit_plan(ledger, validate_plan(assembled, prompt))
        assert recon.outcome is ReconciliationOutcome.NEEDS_REVIEW and not recon.edit_authorized

    # 1. v6 generation [bowl, unbound_attr(depends_on=[])] + solo [unbound_attr].
    gen_prompt = "Generate a bowl, and a red object."
    gen_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "Generate a ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "and a ",
            "right_context": " object",
            "depends_on": [],
            "polarity": "affirmative",
        },
    ]
    gen_nv = [
        {"segment": 0, "excerpt": "Generate a", "left_context": "", "right_context": " bowl"},
        {"segment": 0, "excerpt": ", and a", "left_context": "bowl", "right_context": " red"},
        {"segment": 0, "excerpt": "object", "left_context": "red ", "right_context": "."},
    ]
    gen_ledger = _v6_edit_ledger(
        gen_prompt, gen_rows, non_visual=gen_nv, stage_count_review=False, edit_instruction=False
    )
    assert gen_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    g_by = {(r.text, r.kind): idx for idx, r in enumerate(gen_ledger.requirements)}
    g_bowl = g_by[("bowl", RequirementKind.ENTITY)]
    g_red = g_by[("red", RequirementKind.ATTRIBUTE)]
    schema_gen = edit_schema(gen_ledger, (g_bowl, g_red), prop_policy)
    assert schema_gen["properties"][f"r{g_bowl}"]["properties"]["action"]["enum"] == [
        "needs_human",
        "already_ok",
    ]
    assert schema_gen["properties"][f"r{g_red}"]["properties"]["action"]["enum"] == [
        "needs_human",
        "already_ok",
    ]
    assert "target_requirement_id" not in schema_gen["properties"][f"r{g_red}"]["required"]

    g_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {g_bowl, g_red} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == g_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    _assert_fails_closed(
        gen_ledger, g_verdicts, {g_bowl: add("bowl"), g_red: add("bowl")}, gen_prompt
    )
    _assert_fails_closed(
        gen_ledger,
        g_verdicts,
        {g_bowl: add("bowl"), g_red: add("red")},
        gen_prompt,
        expected_failure_values={PlacementCode.TARGET_AMBIGUOUS, PlacementCode.NOT_ATTEMPTED},
    )
    solo_red_verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == g_red else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    _assert_fails_closed(gen_ledger, solo_red_verdicts, {g_red: add("red")}, gen_prompt)

    # 2. v6 generation [unbound_attr1, unbound_attr2] + unbound EVENT/IDENTITY/COUNT.
    two_attr_prompt = "Generate a red large object."
    two_attr_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "red",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "Generate a ",
            "right_context": " large",
            "depends_on": [],
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "large",
            "kind": "attribute",
            "atomic": True,
            "change_kind": "attribute",
            "role": "final",
            "left_context": "red ",
            "right_context": " object",
            "depends_on": [],
            "polarity": "affirmative",
        },
    ]
    two_attr_nv = [
        {"segment": 0, "excerpt": "Generate a", "left_context": "", "right_context": " red"},
        {"segment": 0, "excerpt": "object", "left_context": "large ", "right_context": "."},
    ]
    two_attr_ledger = _v6_edit_ledger(
        two_attr_prompt,
        two_attr_rows,
        non_visual=two_attr_nv,
        stage_count_review=False,
        edit_instruction=False,
    )
    assert two_attr_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    ta_verdicts = tuple(
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Checked.")
        for _ in two_attr_ledger.requirements
    )
    _assert_fails_closed(
        two_attr_ledger,
        ta_verdicts,
        {0: add("object"), 1: add("object")},
        two_attr_prompt,
    )

    for dep_kind, extra_fields in (
        ("event", {}),
        ("identity", {}),
        (
            "count",
            {
                "count_basis": "total",
                "count_value": 2,
                "count_unit": "single",
                "count_quote": "two",
                "count_noun_quote": "items",
            },
        ),
    ):
        dep_prompt = "Generate a bowl, and two items smiling."
        dep_rows: list[dict[str, Any]] = [
            {
                "segment": 0,
                "excerpt": "bowl",
                "kind": "entity",
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": "Generate a ",
                "right_context": ", and",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "two items" if dep_kind == "count" else "smiling",
                "kind": dep_kind,
                "atomic": True,
                "change_kind": "attribute",
                "role": "final",
                "left_context": ", and " if dep_kind == "count" else "items ",
                "right_context": " smiling" if dep_kind == "count" else ".",
                "depends_on": [],
                "polarity": "affirmative",
                **extra_fields,
            },
        ]
        dep_nv = [
            {"segment": 0, "excerpt": "Generate a", "left_context": "", "right_context": " bowl"},
            {
                "segment": 0,
                "excerpt": ", and two items" if dep_kind != "count" else ", and",
                "left_context": "bowl",
                "right_context": " smiling" if dep_kind != "count" else " two items",
            },
            *(
                [
                    {
                        "segment": 0,
                        "excerpt": "smiling",
                        "left_context": "items ",
                        "right_context": ".",
                    }
                ]
                if dep_kind == "count"
                else []
            ),
        ]
        dep_ledger = _v6_edit_ledger(
            dep_prompt,
            dep_rows,
            non_visual=dep_nv,
            stage_count_review=False,
            edit_instruction=False,
        )
        assert dep_ledger.coverage_verdict is CoverageVerdict.TRUSTED
        d_verdicts = tuple(
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Checked.")
            for _ in dep_ledger.requirements
        )
        _assert_fails_closed(
            dep_ledger,
            d_verdicts,
            {0: add("bowl"), 1: add("bowl")},
            dep_prompt,
        )

    # 3. v6 edit [bowl, smile(retained)], solo [smile(retained)], and retained ENTITY.
    edit_prompt = "Add a bowl, and make the woman smile."
    edit_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "the woman",
            "kind": "entity",
            "atomic": True,
            "change_kind": "pose",
            "role": "retained",
            "left_context": "make ",
            "right_context": " smile",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "smile",
            "kind": "event",
            "atomic": True,
            "change_kind": "pose",
            "role": "final",
            "left_context": "the woman ",
            "right_context": ".",
            "depends_on": [1],
            "polarity": "affirmative",
        },
    ]
    edit_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " bowl"},
        {
            "segment": 0,
            "excerpt": ", and make",
            "left_context": "bowl",
            "right_context": " the woman",
        },
    ]
    edit_ledger = _v6_edit_ledger(
        edit_prompt, edit_rows, non_visual=edit_nv, stage_count_review=False
    )
    assert edit_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    e_by = {(r.text, r.kind): idx for idx, r in enumerate(edit_ledger.requirements)}
    e_bowl = e_by[("bowl", RequirementKind.ENTITY)]
    e_woman = e_by[("the woman", RequirementKind.ENTITY)]
    e_smile = e_by[("smile", RequirementKind.EVENT)]
    schema_edit = edit_schema(edit_ledger, (e_bowl, e_woman, e_smile), prop_policy)
    assert (
        "add_missing_object"
        in schema_edit["properties"][f"r{e_bowl}"]["properties"]["action"]["enum"]
    )
    for idx in (e_woman, e_smile):
        assert schema_edit["properties"][f"r{idx}"]["properties"]["action"]["enum"] == [
            "needs_human",
            "already_ok",
        ]
        assert "target_requirement_id" not in schema_edit["properties"][f"r{idx}"]["required"]

    # [bowl, smile(retained)] merged under "bowl".
    verdicts_bowl_smile = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {e_bowl, e_smile} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == e_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(edit_ledger.requirements))
    )
    _assert_fails_closed(
        edit_ledger,
        verdicts_bowl_smile,
        {e_bowl: add("bowl"), e_smile: add("bowl")},
        edit_prompt,
    )
    # Separate targets for bowl and smile: smile fails TARGET_AMBIGUOUS, bowl NOT_ATTEMPTED.
    _assert_fails_closed(
        edit_ledger,
        verdicts_bowl_smile,
        {e_bowl: add("bowl"), e_smile: add("woman")},
        edit_prompt,
        expected_failure_values={PlacementCode.TARGET_AMBIGUOUS, PlacementCode.NOT_ATTEMPTED},
    )
    # Solo [smile(retained)].
    verdicts_solo_smile = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == e_smile else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(edit_ledger.requirements))
    )
    _assert_fails_closed(edit_ledger, verdicts_solo_smile, {e_smile: add("woman")}, edit_prompt)
    # Retained ENTITY [bowl, woman(retained)] and solo [woman(retained)].
    verdicts_bowl_woman = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in {e_bowl, e_woman} else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == e_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(edit_ledger.requirements))
    )
    _assert_fails_closed(
        edit_ledger,
        verdicts_bowl_woman,
        {e_bowl: add("bowl"), e_woman: add("bowl")},
        edit_prompt,
    )
    verdicts_solo_woman = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == e_woman else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(edit_ledger.requirements))
    )
    _assert_fails_closed(edit_ledger, verdicts_solo_woman, {e_woman: add("woman")}, edit_prompt)

    # 4. Precedence: RELATION_UNSUPPORTED / RELATION_UNESTABLISHED wins before TARGET_AMBIGUOUS.
    prec_prompt = "Add a bowl on the plate, and make the woman smile."
    prec_rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bowl",
            "kind": "entity",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add a ",
            "right_context": " on the",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "plate",
            "kind": "entity",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on the ",
            "right_context": ", and",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "on the plate",
            "kind": "relation",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "bowl ",
            "right_context": ", and",
            "depends_on": [0, 1],
            "relation_type": "on",
            "relation_anchor": 1,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "the woman",
            "kind": "entity",
            "atomic": True,
            "change_kind": "pose",
            "role": "retained",
            "left_context": "make ",
            "right_context": " smile",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "excerpt": "smile",
            "kind": "event",
            "atomic": True,
            "change_kind": "pose",
            "role": "final",
            "left_context": "the woman ",
            "right_context": ".",
            "depends_on": [3],
            "polarity": "affirmative",
        },
    ]
    prec_nv = [
        {"segment": 0, "excerpt": "Add a", "left_context": "", "right_context": " bowl"},
        {
            "segment": 0,
            "excerpt": ", and make",
            "left_context": "plate",
            "right_context": " the woman",
        },
    ]
    prec_ledger = _v6_edit_ledger(
        prec_prompt, prec_rows, non_visual=prec_nv, stage_count_review=False
    )
    p_by = {(r.text, r.kind): idx for idx, r in enumerate(prec_ledger.requirements)}
    p_bowl = p_by[("bowl", RequirementKind.ENTITY)]
    p_plate = p_by[("plate", RequirementKind.ENTITY)]
    p_rel = p_by[("on the plate", RequirementKind.RELATION)]
    p_smile = p_by[("smile", RequirementKind.EVENT)]
    p_verdicts_unseen = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {p_bowl, p_plate, p_rel, p_smile}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED
            if i in {p_bowl, p_plate, p_rel}
            else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(prec_ledger.requirements))
    )
    _assert_fails_closed(
        prec_ledger,
        p_verdicts_unseen,
        {p_bowl: add("bowl"), p_plate: add("bowl"), p_rel: add("bowl"), p_smile: add("bowl")},
        prec_prompt,
        expected_code=PlacementCode.RELATION_UNESTABLISHED,
    )
    assert prec_ledger.language_fields is not None
    other_items = tuple(
        item.model_copy(update={"relation": item.relation.model_copy(update={"relation": "other"})})
        if item.relation is not None
        else item
        for item in prec_ledger.language_fields.items
    )
    other_prec_ledger = prec_ledger.model_copy(
        update={
            "language_fields": prec_ledger.language_fields.model_copy(update={"items": other_items})
        }
    )
    p_verdicts_other = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if i in {p_bowl, p_rel, p_smile}
            else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == p_bowl else ObservationType.VISIBLE,
            "Checked.",
        )
        for i in range(len(other_prec_ledger.requirements))
    )
    _assert_fails_closed(
        other_prec_ledger,
        p_verdicts_other,
        {p_bowl: add("bowl"), p_rel: add("bowl"), p_smile: add("bowl")},
        prec_prompt,
        expected_code=PlacementCode.RELATION_UNSUPPORTED,
    )


def test_edit_obj_01_r19_tall_plant_on_windowsill_uses_bottom_base_fraction() -> None:
    """edit-obj-01 r19: bottom base-strip check admits a tall plant resting on a thin sill."""
    prompt = "a windowsill, a small potted plant, plant on the windowsill"
    ledger = make_ledger(
        prompt,
        [
            ("entity", "a windowsill"),
            ("entity", "a small potted plant"),
            ("relation", "plant on the windowsill"),
        ],
        relations={2: ("on", 0)},
    )
    verdict_tuple = verdicts(SAT, MISSING, WRONG)
    proposals = {
        1: add("small potted plant"),
        2: add("small potted plant", "Put the small potted plant on the windowsill."),
    }
    sill_px = [215, 440, 890, 500]
    plant_px = [225, 370, 295, 455]
    sill_box = (0.215, 0.440, 0.890, 0.500)
    plant_box = (0.225, 0.370, 0.295, 0.455)
    anchor = PlacementAnchor("a windowsill", "on", sill_box)

    assert not _relation_holds(anchor, plant_box, LIMITS)
    narrow_limits = replace(LIMITS, host_contact_base_fraction=0.25)
    assert _relation_holds(anchor, plant_box, narrow_limits)
    assert not _relation_holds(anchor, (0.225, 0.300, 0.295, 0.435), narrow_limits)
    assert not _relation_holds(anchor, (0.225, 0.440, 0.295, 0.580), narrow_limits)

    def _reply(new_box: list[int]) -> dict[str, Any]:
        return {
            "object": "small potted plant",
            "count_form": "unquantified",
            "count_value": 1,
            "count_span": "a small potted plant",
            "existing_boxes": [],
            "visible_count": 0,
            "anchor": {
                "name": "a windowsill",
                "relation": "on",
                "keep_item": "k0",
                "box": sill_px,
            },
            "keep": {"k0": {"item": "a windowsill", "boxes": [sill_px]}},
            "scene_objects": [],
            "new_boxes": [new_box],
            "status": "proposed",
        }

    assert codes_for(ledger, verdict_tuple, proposals, _reply(plant_px), limits=LIMITS) == (
        PlacementCode.RELATION_UNSATISFIED.value,
    )
    outcome = decide(ledger, verdict_tuple, proposals, _reply(plant_px), limits=narrow_limits)
    assert outcome.review_reason_codes() == ()
    plan_dict = assemble_audit_plan(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, placements=outcome
    )
    placement_regions = [item for item in plan_dict["regions"] if item["kind"] == "placement"]
    assert len(placement_regions) == 1
    assert placement_regions[0]["host_relation"] == "on"
    validated = validate_plan(plan_dict, prompt)
    assert validated.regions[1].host_relation == "on"
    reconciliation = reconcile_audit_plan(ledger, validated)
    assert reconciliation.outcome is ReconciliationOutcome.EDIT and reconciliation.edit_authorized

    # Floating above or base overhanging below the sill still fails under narrowed base contact.
    assert codes_for(
        ledger, verdict_tuple, proposals, _reply([225, 300, 295, 435]), limits=narrow_limits
    ) == (PlacementCode.RELATION_UNSATISFIED.value,)
    # Sub-ULP positive base fraction produces a zero-area strip and returns False safely.
    assert not _relation_holds(anchor, plant_box, replace(LIMITS, host_contact_base_fraction=1e-17))
    assert codes_for(
        ledger, verdict_tuple, proposals, _reply([225, 440, 295, 580]), limits=narrow_limits
    ) == (PlacementCode.RELATION_UNSATISFIED.value,)

    for bad in (0.0, -0.1, 1.1, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            replace(LIMITS, host_contact_base_fraction=bad)


def test_in_relation_keeps_full_box_contact_when_base_fraction_is_narrowed() -> None:
    """'in' relation enforces full-box overlap even when host_contact_base_fraction < 1.0."""
    from image_correction.audit_plan import RegionProposal

    frame_px = [250, 250, 500, 500]
    painting_px = [300, 100, 400, 420]
    host_box = (0.25, 0.25, 0.50, 0.50)
    cand_box = (0.30, 0.10, 0.40, 0.42)
    anchor = PlacementAnchor("a frame", "in", host_box)

    strict_in = replace(LIMITS, min_host_contact_fraction=0.6, host_contact_base_fraction=0.25)
    assert not _relation_holds(anchor, cand_box, strict_in)

    prompt = "a frame, a painting, painting in the frame"
    ledger = make_ledger(
        prompt,
        [("entity", "a frame"), ("entity", "a painting"), ("relation", "painting in the frame")],
        relations={2: ("in", 0)},
    )
    verdict_tuple = verdicts(SAT, MISSING, WRONG)
    proposals = {
        1: add("painting"),
        2: add("painting", "Put the painting in the frame."),
    }
    reply = {
        "object": "painting",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "a painting",
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "a frame", "relation": "in", "keep_item": "k0", "box": frame_px},
        "keep": {"k0": {"item": "a frame", "boxes": [frame_px]}},
        "scene_objects": [],
        "new_boxes": [painting_px],
        "status": "proposed",
    }
    assert codes_for(ledger, verdict_tuple, proposals, reply, limits=strict_in) == (
        PlacementCode.RELATION_UNSATISFIED.value,
    )

    relaxed_in = replace(LIMITS, min_host_contact_fraction=0.5, host_contact_base_fraction=0.25)
    outcome = decide(ledger, verdict_tuple, proposals, reply, limits=relaxed_in)
    assert outcome.review_reason_codes() == ()
    plan_dict = assemble_audit_plan(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, placements=outcome
    )
    validated = validate_plan(plan_dict, prompt)
    assert validated.regions[1].host_relation == "in"

    # Unhosted placement omits host_relation completely so serialized plan digest stays unchanged.
    cat_ledger_val, cat_verdicts, cat_proposals = cat_case()
    cat_outcome = decide(cat_ledger_val, cat_verdicts, cat_proposals, cat_reply())
    cat_plan = validate_plan(
        assemble_audit_plan(
            ledger=cat_ledger_val,
            verdicts=cat_verdicts,
            proposals=cat_proposals,
            placements=cat_outcome,
        ),
        CAT_PROMPT,
    )
    assert "host_relation" not in cat_plan.regions[0].model_dump()

    for bad_payload in (
        {
            "id": "r1",
            "kind": "existing",
            "target_entity_ids": ["e1"],
            "sam_text": "table",
            "selection": "one",
            "selector_box_xyxy_norm": None,
            "parent_region_id": None,
            "box_xyxy_norm": None,
            "host_relation": "on",
            "purpose": "Existing table.",
        },
        {
            "id": "r1",
            "kind": "placement",
            "target_entity_ids": ["e1"],
            "sam_text": None,
            "selection": None,
            "selector_box_xyxy_norm": None,
            "parent_region_id": None,
            "box_xyxy_norm": [0.1, 0.1, 0.5, 0.5],
            "host_relation": "on",
            "purpose": "Unhosted placement.",
        },
    ):
        with pytest.raises(ValidationError, match="host_relation requires a hosted placement"):
            RegionProposal.model_validate(bad_payload)


def _vacant_region_case(
    planner_role: str = "free_region", *, relation_change_kind: str = "layout"
) -> tuple[RequirementLedger, PlacementGroup, dict[str, Any], AnchorObservation]:
    from tests.unit.test_free_region_wire import ANCHOR_BOX, SOURCE, placed_ledger

    ledger = placed_ledger(planner_role, relation_change_kind=relation_change_kind)
    anchor = next(
        i for i, item in enumerate(ledger.requirements) if item.text == "empty right area"
    )
    added = next(i for i, item in enumerate(ledger.requirements) if item.text == "bowl")
    row = ledger.requirements[anchor]
    group = PlacementGroup(
        0,
        "bowl",
        (added,),
        (anchor,),
        (),
        "on",
        row.text,
        (anchor,),
        row.id,
    )
    wire = {
        "object": "bowl",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "bowl",
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {
            "name": row.text,
            "relation": "on",
            "keep_item": "k0",
            "box": ANCHOR_BOX.copy(),
            "role": "free_region",
        },
        "keep": {"k0": {"item": row.text, "boxes": [ANCHOR_BOX.copy()]}},
        "scene_objects": [{"name": "table", "box": [0, 110, 1000, 1000]}],
        "new_boxes": [[600, 520, 900, 700]],
        "status": "proposed",
    }
    witness = AnchorObservation(
        row.id, "vacant_region", tuple(ANCHOR_BOX), SOURCE.sha256, ledger.sha256
    )
    return ledger, group, wire, witness


@pytest.mark.parametrize(
    "dissent", ["planner", "source", "placement", "missing", "source_hash", "scene", None]
)
def test_x01_free_region_exemption_requires_all_three_votes(dissent: str | None) -> None:
    ledger, group, wire, witness = _vacant_region_case(
        "physical" if dissent == "planner" else "free_region"
    )
    if dissent == "source":
        witness = replace(witness, role="occupied", box=None)
    if dissent == "placement":
        wire["anchor"]["role"] = "uncertain"
    if dissent == "scene":
        wire["scene_objects"].append({"name": "sign", "box": wire["anchor"]["box"]})
    limits = replace(LIMITS, max_occlusion_fraction=0.2)
    reply = parse_placement_reply(ledger, group, limits, wire)
    decision = validate_placement(
        ledger,
        group,
        reply,
        limits,
        original_prompt="Add a bowl on the empty right area.",
        anchor_observations=() if dissent == "missing" else (witness,),
        source_sha256="a" * 64 if dissent == "source_hash" else witness.source_sha256,
    )
    assert decision.code is (None if dissent is None else PlacementCode.OCCLUSION_EXCEEDED)
    if dissent is None:
        assert decision.occludables == reply.scene_boxes
        assert decision.vacant_region == witness


@pytest.mark.parametrize("edge", [0, 1, 2, 3])
def test_free_region_refuses_a_one_grid_unit_spill(edge: int) -> None:
    ledger, group, wire, witness = _vacant_region_case()
    footprint = wire["new_boxes"][0]
    footprint[edge] = wire["anchor"]["box"][edge]
    limits = replace(LIMITS, max_occlusion_fraction=0.2)
    for spill in (False, True):
        if spill:
            footprint[edge] += -1 if edge < 2 else 1
        wire["new_boxes"] = [footprint]
        result = validate_placement(
            ledger,
            group,
            parse_placement_reply(ledger, group, limits, wire),
            limits,
            original_prompt="Add a bowl on the empty right area.",
            anchor_observations=(witness,),
            source_sha256=witness.source_sha256,
        )
        assert result.code is (PlacementCode.RELATION_UNSATISFIED if spill else None)


def test_free_region_witness_iou_follows_the_existing_profile_gate() -> None:
    ledger, group, wire, witness = _vacant_region_case()
    witness = replace(witness, box=(580, 450, 940, 880))
    for gate, expected in ((0.8, None), (0.9, PlacementCode.OCCLUSION_EXCEEDED)):
        limits = replace(LIMITS, max_occlusion_fraction=0.2, host_match_min_iou=gate)
        result = validate_placement(
            ledger,
            group,
            parse_placement_reply(ledger, group, limits, wire),
            limits,
            original_prompt="Add a bowl on the empty right area.",
            anchor_observations=(witness,),
            source_sha256=witness.source_sha256,
        )
        assert result.code is expected


@pytest.mark.parametrize("drift", [False, True])
def test_free_region_chunk_replay_checks_stable_role_and_physical_inventory(drift: bool) -> None:
    ledger, group, wire, witness = _vacant_region_case()
    region = (100, 100, 900, 900)
    witness = replace(witness, box=region)
    wire["anchor"]["box"] = list(region)
    wire["keep"]["k0"]["boxes"] = [list(region)]
    wire["count_value"] = MAX_ADDED_INSTANCES + 1
    wire["scene_objects"] = [{"name": "vase", "box": [0, 0, 100, 100]}]
    wire["new_boxes"] = [
        [x, y, x + 50, y + 50] for x in range(100, 700, 75) for y in range(100, 700, 75)
    ]
    assert len(wire["new_boxes"]) == MAX_ADDED_INSTANCES
    limits = replace(LIMITS, max_occlusion_fraction=0.2, automatic=True)
    session = PlacementSession(
        ledger=ledger,
        plan=PlacementPlan((group,), {}),
        limits=limits,
        original_prompt="Add a bowl on the empty right area.",
        anchor_observations=(witness,),
        source_sha256=witness.source_sha256,
    )
    first = session.next_call()
    assert first is not None
    session.record(first, session.parse(first, wire))
    second = session.next_call()
    assert second is not None
    wire["new_boxes"] = [[800, 800, 850, 850]]
    if drift:
        wire["scene_objects"][0]["name"] = "globe"
    session.record(second, session.parse(second, wire))
    (result,) = session.outcome().decisions
    assert result.code is (PlacementCode.RELATION_UNSATISFIED if drift else None)
    if not drift:
        assert len(result.new_boxes) == MAX_ADDED_INSTANCES + 1


def test_source_only_audit_and_automatic_replay_agree_on_x01_geometry(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from image_correction.audit_receipt import ConfiguredAuditIdentity
    from image_correction.automatic_placement import (
        derive_selection,
        verify_placement_anchor_source,
    )
    from image_correction.paths import ProjectPaths
    from image_correction.reviewed_placement import PendingPlacementEvidence
    from tests.unit.reviewed_placement_fixtures import placement_fixture
    from tests.unit.test_automatic_add_selection import LIMITS as AUTO_LIMITS
    from tests.unit.test_free_region_wire import ORIGINAL, observation_reply

    ledger, group, wire, _ = _vacant_region_case(relation_change_kind="object_add")
    _, observed = observation_reply(ledger)
    subject = ledger.requirements[group.indices[0]]
    draft = {}
    for index, requirement in enumerate(ledger.requirements):
        if requirement.kind is RequirementKind.RELATION or requirement.id == subject.id:
            observed[f"r{index}"]["answer"] = "no - missing"
            draft[f"r{index}"] = {
                "requirement": requirement.text,
                "instruction": "Place the bowl in the requested position.",
                "action": "add_missing_object",
                "target": "bowl",
                "target_requirement_id": subject.id,
            }
    transport = ScriptedTransport([json.dumps(observed), json.dumps(draft), json.dumps(wire)])
    request, source = request_and_source(project_tmp, "free-region-x01")
    request = request.model_copy(
        update={
            "original_prompt": ORIGINAL.raw_content,
            "enhanced_prompt": None,
            "policy": reviewed(max_extra_vlm_calls=1),
        }
    )
    execution = _service(
        project_tmp,
        transport,
        replace(
            LIMITS,
            max_occlusion_fraction=0.2,
            automatic=True,
            planning_budget_seconds=120.0,
        ),
    ).audit(
        AuditInvocation(
            request=request,
            source_image=source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
            trusted_requirement_ledger=ledger,
        )
    )
    assert len(transport.calls) == 3
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)
    proposal = execution.placement_proposal
    receipt = execution.qwen_live_receipt
    assert proposal is not None and receipt is not None and receipt.anchor_observation is not None
    evidence = PendingPlacementEvidence.from_execution(proposal)
    planning_bytes = json.dumps(
        {
            "status": "needs_review",
            "placement_receipt": receipt.model_dump(mode="json"),
        }
    ).encode()
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            requirement_planner=SimpleNamespace(
                audit_not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
            ),
        ),
        project_paths=ProjectPaths(project_tmp),
    )
    monkeypatch.setattr(
        "image_correction.automatic_placement.configured_audit_identity",
        lambda _: ConfiguredAuditIdentity("local", "local_live", receipt.model_id, 65_536),
    )
    replay = verify_placement_anchor_source(
        resolved,
        request,
        ledger,
        evidence,
        receipt.plan_sha256,
        planning_bytes,
    )
    profile = placement_fixture("A3").proposal.placement_settings.model_copy(
        update={"max_occlusion_fraction": 0.2}
    )
    derived = derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256=receipt.plan_sha256,
        planning=profile,
        guard=None,
        limits=AUTO_LIMITS,
        anchor_replay=replay,
    )
    assert derived.boxes == ((600, 520, 900, 700),)


@given(
    footprints=st.lists(
        st.tuples(st.integers(2, 5), st.integers(2, 5)), min_size=1, max_size=3, unique=True
    ),
    target=st.tuples(st.integers(2, 4), st.integers(2, 4)),
    cap=st.sampled_from([0.0, 0.125, 0.25, 0.5, 0.75]),
    represented_by=st.sampled_from(["physical_host", "scene", "identical_scene", "existing"]),
)
def test_property_free_region_preserves_physical_union_limit(
    footprints: list[tuple[int, int]],
    target: tuple[int, int],
    cap: float,
    represented_by: str,
) -> None:
    ledger, group, wire, witness = _vacant_region_case(
        "physical" if represented_by == "physical_host" else "free_region"
    )
    scale = 125
    region_cells = {(x, y) for x in range(2, 6) for y in range(2, 6)}
    region_box = (250, 250, 750, 750)
    keep = wire["keep"]["k0"]
    wire["anchor"]["box"] = list(region_box)
    keep["boxes"] = [list(region_box)]
    witness = replace(witness, box=region_box)
    wire["new_boxes"] = [
        [x * scale, y * scale, (x + 1) * scale, (y + 1) * scale] for x, y in footprints
    ]
    wire["count_value"] = len(footprints)
    x, y = target
    physical_box = [x * scale, y * scale, (x + 2) * scale, (y + 2) * scale]
    physical_cells = {(dx, dy) for dx in range(x, x + 2) for dy in range(y, y + 2)}
    wire["scene_objects"] = []
    if represented_by in ("physical_host", "identical_scene"):
        physical_box = list(region_box)
        physical_cells = region_cells
    if represented_by in ("scene", "identical_scene"):
        wire["scene_objects"] = [{"name": "physical object", "box": physical_box}]
    if represented_by == "existing":
        wire["existing_boxes"] = [physical_box]
        wire["visible_count"] = 1
    limits = replace(LIMITS, max_occlusion_fraction=cap, max_instance_scale_ratio=4.0)
    result = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, limits, wire),
        limits,
        original_prompt="Add a bowl on the empty right area.",
        anchor_observations=(witness,),
        source_sha256=witness.source_sha256,
    )
    above_cap = len(physical_cells.intersection(footprints)) > cap * len(physical_cells)
    assert result.code is (PlacementCode.OCCLUSION_EXCEEDED if above_cap else None)
