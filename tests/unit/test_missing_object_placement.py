"""C2: placement of an object that a requirement adds (user decisions 123 and 124b).

Every Qwen reply here is scripted by ``ScriptedTransport``, a labeled test double, and
every SAM answer by the labeled ``SamExecutor`` double from the support-assembly tests.
No model, SAM worker or editor runs; nothing here is live evidence.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from pydantic import ValidationError

import image_correction.support_assembly as assembly_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    Recommendation,
    RegionKind,
    RequirementStatus,
)
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
)
from image_correction.config import (
    ConfigurationError,
    PlacementPlanningSettings,
    RuntimeSettings,
    load_runtime_settings,
    placement_host_contact_fraction,
    runtime_settings_profile_payload,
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
    HOST_MATCH_MIN_IOU,
    MAX_ADDED_INSTANCES,
    MAX_PLACEMENT_GROUPS,
    MAX_SCENE_OBJECTS,
    MIN_HOST_SUPPORT_FRACTION,
    PLACEMENT_REVISION,
    EditProposal,
    ObservationVerdict,
    PlacementAnchor,
    PlacementCode,
    PlacementDecision,
    PlacementGroup,
    PlacementLimits,
    PlacementOutcome,
    PlacementPlan,
    _relation_holds,
    assemble_audit_plan,
    finalize_placements,
    location_phrase,
    parse_placement_reply,
    placement_groups,
    placement_schema,
    render_placement_prompt,
    trusted_count,
    trusted_relation,
    validate_placement,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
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
from image_correction.requirement_runtime import placement_limits_from_settings
from image_correction.support_assembly import (
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.integration.test_qwen_audit_service import request_and_source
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
CUP_PROMPT = "a wooden table, a cup on the table"
COUNT_PROMPT = "a wooden table, two cups on the table"

LIMITS = PlacementLimits(
    max_placements_per_audit=2,
    max_added_instances=2,
    min_box_area_fraction=0.002,
    max_box_area_fraction=0.25,
    max_occlusion_fraction=0.3,
    min_host_contact_fraction=0.2,
    max_adjacency_gap_fraction=0.05,
    max_instance_scale_ratio=3.0,
    max_schema_repairs=1,
    request_timeout_seconds=30.0,
)

SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)
MISSING = (RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
HIDDEN = (RequirementStatus.UNVERIFIABLE, ObservationType.OCCLUDED)


def make_ledger(
    prompt: str, items: list[tuple[str, str]], *, max_excerpt_units: int = 4
) -> RequirementLedger:
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "2",
            "stage": "requirement_planning",
            "requirements": [
                {
                    "segment": next(
                        segment.index
                        for segment in planner_segments(
                            original, max_atomic_excerpt_units=max_excerpt_units
                        )
                        if excerpt in segment.text
                    ),
                    "kind": kind,
                    "excerpt": excerpt,
                }
                for kind, excerpt in items
            ],
        }
    )
    return ledger_from_planner_payload(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.QWEN,
        provider_id="qwen-primary",
        attempts=(),
        max_atomic_excerpt_units=max_excerpt_units,
    )


def cat_ledger() -> RequirementLedger:
    return make_ledger(
        CAT_PROMPT,
        [
            ("entity", "a bench"),
            ("global", "in a park"),
            ("entity", "a cat"),
            ("negative", "no dog"),
        ],
    )


def cup_ledger() -> RequirementLedger:
    return make_ledger(
        CUP_PROMPT,
        [("entity", "a wooden table"), ("entity", "a cup"), ("relation", "a cup on the table")],
    )


def count_ledger(prompt: str = COUNT_PROMPT, count: str = "two cups") -> RequirementLedger:
    return make_ledger(
        prompt,
        [("entity", "a wooden table"), ("count", count), ("relation", "cups on the table")],
    )


def verdicts(*pairs: tuple[RequirementStatus, ObservationType]) -> tuple[ObservationVerdict, ...]:
    return tuple(ObservationVerdict(status, observation, "Seen.") for status, observation in pairs)


def approved(**changes: Any) -> CorrectionPolicy:
    return CorrectionPolicy.model_validate(
        {
            "allow_global_edit": True,
            "placement_approval": "approved_scope",
            "preservation_mode": "semantic",
            **changes,
        }
    )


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


def cat_reply(**changes: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "object": "cat",
        "required_total": 1,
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
    anchor: dict[str, Any] = {"name": "table", "relation": "on", "keep_item": "k0", "box": TABLE}
    anchor.update(changes)
    return anchor


def count_reply(**changes: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "object": "cup",
        "required_total": 2,
        "existing_boxes": [EXISTING_CUP],
        "visible_count": 1,
        "anchor": table_anchor(),
        "keep": {"k0": {"item": "a wooden table", "boxes": [TABLE]}},
        "scene_objects": [],
        "new_boxes": [[500, 480, 600, 580]],
        "status": "proposed",
    }
    reply.update(changes)
    return reply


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
    decision = validate_placement(
        ledger, group, parse_placement_reply(ledger, group, limits, reply), limits
    )
    return finalize_placements(plan, (decision,), limits)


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
    assert PLACEMENT_REVISION == "PLACEMENT_REFINE_V08"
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
    assert group.required_total == 1 and group.relation is None
    assert group.visible_keep_indices == (0,)
    schema = placement_schema(ledger, group, LIMITS)
    assert schema["required"] == [
        "object",
        "required_total",
        "existing_boxes",
        "visible_count",
        "keep",
        "scene_objects",
        "forbidden_conflict",
        "new_boxes",
        "status",
    ]
    assert schema["properties"]["object"]["const"] == "cat"
    assert schema["properties"]["required_total"]["const"] == 1
    assert schema["properties"]["keep"]["properties"]["k0"]["properties"]["item"]["const"] == (
        "a bench"
    )
    assert schema["properties"]["scene_objects"]["maxItems"] == MAX_SCENE_OBJECTS
    assert schema["properties"]["forbidden_conflict"]["enum"] == ["none", "n0"]
    assert schema["properties"]["new_boxes"]["maxItems"] == LIMITS.max_added_instances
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
    assert payload["required_total"] == 1
    assert payload["must_not_appear"] == [{"key": "n0", "item": "no dog"}]
    assert payload["keep_items"] == [{"key": "k0", "item": "a bench"}]
    assert "scene_objects" in prompt.system_text


def test_relation_anchor_name_and_relation_are_fixed_by_the_trusted_text() -> None:
    ledger, verdict_tuple, proposals = count_case()
    group = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    ).groups[0]
    assert (group.required_total, group.relation, group.anchor_name) == (2, "on", "table")
    anchor = placement_schema(ledger, group, LIMITS)["properties"]["anchor"]
    assert anchor["required"] == ["name", "relation", "keep_item", "box"]
    assert anchor["properties"]["name"]["const"] == "table"
    assert anchor["properties"]["relation"]["const"] == "on"
    # The model cannot answer another relation or anchor: both are structural slips.
    for wrong in (table_anchor(relation="above"), table_anchor(name="floor")):
        with pytest.raises(ValidationError):
            parse_placement_reply(ledger, group, LIMITS, count_reply(anchor=wrong))
    with pytest.raises(ValidationError):
        parse_placement_reply(ledger, group, LIMITS, count_reply(required_total=3))


def _manifest() -> Any:
    from image_correction.vlm_prompts import ImageManifestEntry

    return ImageManifestEntry(
        label="SOURCE", image_id="source-1", sha256=SOURCE_SHA, width=8, height=8
    )


@pytest.mark.parametrize(
    "text,target,expected",
    [
        ("two cups", "cup", 2),
        ("3 cups", "cup", 3),
        ("exactly twelve birds", "bird", 12),
        ("there are two red cups on the table", "cup", None),
        ("two coffee cups", "coffee cup", 2),
        ("a pair of cups", "cup", None),
        ("two pairs of cups", "cup", None),
        ("two sets of cups", "cup", None),
        ("a dozen cups", "cup", None),
        ("twenty two cups", "cup", None),
        ("twenty-two cups", "cup", None),
        ("forty two cups", "cup", None),
        ("a stack of two cups", "cup", None),
        ("more than two cats", "cat", None),
        ("at least two cats", "cat", None),
        ("at most two cats", "cat", None),
        ("fewer than three cats", "cat", None),
        ("less than three cats", "cat", None),
        ("over two cats", "cat", None),
        ("under three cats", "cat", None),
        ("up to three cats", "cat", None),
        ("two more cats", "cat", None),
        ("two to three cats", "cat", None),
        ("2-3 cats", "cat", None),
        ("two cups on three plates", "cup", None),
        ("two cat bowls", "cat", None),
        ("the second cup", "cup", None),
        ("2nd cup", "cup", None),
        ("1000 cups", "cup", None),
        ("zero cups", "cup", None),
        ("not two cups", "cup", None),
        ("cups, two", "cup", None),
        # Opus F1 (attempt 3): a symbol attached to the number once gave an exact total.
        (">2 cats", "cat", None),
        ("<3 cats", "cat", None),
        ("~2 cats", "cat", None),
        ("\u22652 cats", "cat", None),
        ("+2 cats", "cat", None),
        ("#2 cats", "cat", None),
        ("with >2 cats", "cat", None),
        ("there are ~3 cats", "cat", None),
        # Further spellings outside the allowlist grammar.
        ("\uff12 cups", "cup", 2),
        ("2x cups", "cup", None),
        ("two-ish cups", "cup", None),
        ("2+ cats", "cat", None),
        ("~ 2 cats", "cat", None),
        ("2 ~cats", "cat", None),
        ("2 cats+", "cat", None),
        ("2 ~ cats", "cat", None),
        ("two cups on \uff12 plates", "cup", None),
        ("2\u00b2 cats", "cat", 22),
        ("(two cups)", "cup", None),
        ("two cups or more", "cup", None),
        ("two cups each", "cup", None),
        ("two cups.", "cup", 2),
        ("a table and two cups", "cup", None),
    ],
)
def test_trusted_count_reads_one_plain_cardinal_of_the_target(
    text: str, target: str, expected: int | None
) -> None:
    assert trusted_count(text, target) == expected


@pytest.mark.parametrize(
    "text,target,expected",
    [
        # SOL61 F1 and the PM's separated-prefix cases.
        ("> exactly 2 cats", "cat", None),
        ("< exactly 3 cats", "cat", None),
        ("~ exactly 2 cats", "cat", None),
        ("\u2265 exactly 2 cats", "cat", None),
        ("\u2212 exactly 2 cats", "cat", None),
        ("> 2 cups", "cup", None),
        ("~ 3 dogs", "dog", None),
        ("at most 3 cats", "cat", None),
        ("up to 3 cats", "cat", None),
        ("under 3 cats", "cat", None),
        ("unknown exactly 3 cats", "cat", None),
        ("there are exactly two cups", "cup", 2),
        # Both reviews' Unicode, case, range and decimal probes.
        ("two\u00a0cups", "cup", 2),
        ("two\u202fcups", "cup", 2),
        ("two\tcups", "cup", 2),
        ("two\u2028cups", "cup", 2),
        ("TWO cups", "cup", 2),
        ("Two Cups", "cup", 2),
        ("\u22122 cups", "cup", None),
        ("\u0662 cups", "cup", None),
        ("\u0968 cups", "cup", None),
        ("\uff12 cups", "cup", 2),
        ("\u2161 cups", "cup", None),
        ("\u00b2 cups", "cup", 2),
        ("2\ufe0f\u20e3 cups", "cup", None),
        ("2\u0301 cups", "cup", None),
        ("tw\u200do cups", "cup", None),
        ("two\u200b cups", "cup", None),
        ("two cu\u200bps", "cup", None),
        ("\uff34\uff37\uff2f cups", "cup", 2),
        ("tw\u043e cups", "cup", None),
        ("0 cups", "cup", None),
        ("01 cups", "cup", None),
        ("1000 cups", "cup", None),
        ("2.0 cups", "cup", None),
        ("2-3 cups", "cup", None),
        ("1 cups", "cup", 1),
        ("999 cups", "cup", 999),
        # OPUS55 P3 scale words, including their plural forms.
        ("two billion stars", "star", None),
        ("two billions of stars", "star", None),
        ("two trillion stars", "star", None),
        ("two trillions of stars", "star", None),
        # Noun spelling, possessives, incidental quantities and residual readings.
        ("a cup and a saucer", "cup", None),
        ("one cup and one saucer", "cup", None),
        ("one cups", "cup", 1),
        ("the one cup", "cup", 1),
        ("a saucer and one cup", "cup", None),
        ("two coffee-cups", "cup", None),
        ("two tea-cups", "cup", None),
        ("two cat's bowls", "bowl", None),
        ("the cat's two kittens", "kitten", None),
        ("two cats' bowls", "bowl", None),
        ("two cat\u2019s bowls", "bowl", None),
        ("the cat\u2019s two kittens", "kitten", None),
        ("two cats\u2019 bowls", "bowl", None),
        ("two cup handles", "cup", None),
        ("one cup is red", "cup", None),
        ("two cups or above", "cup", None),
        ("two cups or higher", "cup", None),
        ("with two further cups", "cup", None),
        ("with two new cups", "cup", None),
        ("two cups, give or take", "cup", None),
        ("two cups?", "cup", None),
        ("two cups per plate", "cup", None),
        ("two cups apiece", "cup", None),
        ("two cups too", "cup", None),
        ("two cups, minus a cup", "cup", None),
        ("a cup and two cups", "cup", None),
        ("two cups and a cup", "cup", None),
        ("a cup with two handles", "cup", None),
        ("two cups with no handles", "cup", None),
        ("a double bed", "bed", None),
        ("a cup with one handle", "cup", None),
        ("a table set for dinner", "table", None),
        ("first floor", "floor", None),
        ("a 3D logo", "logo", None),
        ("two cups, one cup is red", "cup", None),
        ("a balcony on the two-story house", "balcony", None),
        ("Exactly three children", "children", 3),
        ("The three children are playing together.", "children", 3),
    ],
)
def test_attempt4_review_count_probes_are_tracked(
    text: str, target: str, expected: int | None
) -> None:
    """Pin every named parser probe; unknown syntax never establishes a total."""
    assert trusted_count(text, target) == expected


@pytest.mark.parametrize(
    "apostrophe", ["'", "\u2019", "\u02bc", "\uff07", "\u00b4", "`", "\u2018", "\u2032", ""]
)
@pytest.mark.parametrize("uppercase", [False, True])
@pytest.mark.parametrize(
    "contracted", ["doesn't", "don't", "isn't", "aren't", "won't", "can't", "shouldn't"]
)
@pytest.mark.parametrize(
    "template",
    ["the table {negation} have two cups", "two cups on the table {negation} belong here"],
)
def test_contracted_negation_anywhere_refuses_the_bound_count(
    apostrophe: str, contracted: str, template: str, uppercase: bool
) -> None:
    text = template.format(negation=contracted.replace("'", apostrophe))
    text = text.upper() if uppercase else text
    assert trusted_count(text, "cup") is None
    ledger = make_ledger(text, [("count", text)], max_excerpt_units=16)
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}
    ledger = make_ledger(f"a cup, {text}", [("entity", "a cup"), ("count", text)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


@pytest.mark.parametrize("negation", ["cannot", "nor", "neither", "nobody", "nothing", "none"])
@pytest.mark.parametrize(
    "template", ["{negation} has two cups", "two cups on the table, {negation}"]
)
def test_lexical_negation_anywhere_refuses_the_bound_count(negation: str, template: str) -> None:
    assert trusted_count(template.format(negation=negation), "cup") is None


@pytest.mark.parametrize(
    "text",
    [
        "the table cannot have two cups",
        "cannot have two cups",
        "can't have two cups",
        "can\u2019t have two cups",
        "neither are there two cups",
        "nor are there two cups",
        "nobody has two cups",
        "nothing has two cups",
        "there aren't two cups",
        "there aren\u2019t two cups",
        "shouldn't have two cups",
        "shouldn\u2019t have two cups",
        "doesn't have two cups",
        "doesn\u2019t have two cups",
        "not two cups",
    ],
)
@pytest.mark.parametrize("kind", ["count", "negative"])
def test_attempt4_negation_grouping_probes_are_tracked(text: str, kind: str) -> None:
    ledger = make_ledger(f"a cup, {text}", [("entity", "a cup"), (kind, text)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    expected = (
        PlacementCode.CONFLICTS_WITH_NEGATION
        if kind == "negative"
        else PlacementCode.COUNT_UNESTABLISHED
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: expected}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("a cup on the table", ("on", "table")),
        ("a cat on top of the wooden bench", ("on", "wooden bench")),
        ("the cat is on the bench and sleeping", ("on", "bench")),
        ("a lamp above the table", ("above", "table")),
        ("a rug below the sofa", ("below", "sofa")),
        ("a rug under the sofa", PlacementCode.RELATION_UNSUPPORTED),
        ("a dog underneath the table", PlacementCode.RELATION_UNSUPPORTED),
        ("a cat beneath the bench", PlacementCode.RELATION_UNSUPPORTED),
        ("a blanket over the sofa", PlacementCode.RELATION_UNSUPPORTED),
        ("fish in the bowl", ("in", "bowl")),
        ("a vase to the left of the lamp", ("left of", "lamp")),
        ("a vase right of the lamp", ("right of", "lamp")),
        ("a dog beside the bench", ("next to", "bench")),
        ("a cat behind the sofa", PlacementCode.RELATION_UNSUPPORTED),
        ("a cup in front of the laptop", PlacementCode.RELATION_UNSUPPORTED),
        ("a cup on the table next to the lamp", PlacementCode.RELATION_UNESTABLISHED),
        ("the cups match", PlacementCode.RELATION_UNESTABLISHED),
    ],
)
def test_trusted_relation_maps_the_requirement_strictly(text: str, expected: object) -> None:
    assert trusted_relation(text) == expected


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
    prompt: str,
) -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    return make_ledger(prompt, [("relation", prompt)]), verdicts(MISSING), {0: add("lamp")}


def _lamp_reply(relation: str, box: list[int]) -> dict[str, Any]:
    return {
        "object": "lamp",
        "required_total": 1,
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "table", "relation": relation, "box": TABLE},
        "scene_objects": [],
        "new_boxes": [box],
        "status": "proposed",
    }


def test_above_never_satisfies_on_and_on_never_satisfies_above() -> None:
    resting = [400, 500, 500, 600]
    floating = [400, 200, 500, 300]
    on = _lamp_case("a lamp on the table")
    above = _lamp_case("a lamp above the table")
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
        (
            cat_reply(existing_boxes=[[0, 0, 100, 100]], visible_count=1),
            PlacementCode.COUNT_INCONSISTENT,
        ),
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


def test_next_to_within_the_adjacency_gap_is_accepted() -> None:
    ledger = make_ledger("a cat beside the bench", [("relation", "a cat beside the bench")])
    case = (ledger, verdicts(MISSING), {0: add("cat")})
    reply = {
        "object": "cat",
        "required_total": 1,
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "bench", "relation": "next to", "box": BENCH},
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
    assert host.kind is RegionKind.EXISTING and host.sam_text == "table"
    assert host.selection is not None and host.selection.value == "all"
    placement = by_id["region_place_0_0"]
    assert placement.parent_region_id == "region_host_0"
    assert placement.purpose.endswith(", on the table.")
    assert edit.region_ids == ("region_host_0", "region_place_0_0")


def test_the_total_count_is_checked_against_the_trusted_number() -> None:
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
    five = count_ledger("a wooden table, five cups on the table", "five cups")
    over = count_reply(required_total=5, new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]])
    assert codes_for(*count_case(five), over) == (PlacementCode.COUNT_EXCEEDS_LIMIT.value,)


def test_added_instance_limit_follows_configuration() -> None:
    three = count_ledger("a wooden table, three cups on the table", "three cups")
    ledger, verdict_tuple, proposals = count_case(three)
    reply = count_reply(required_total=3, new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]])
    assert codes_for(ledger, verdict_tuple, proposals, reply) == ()
    single = replace(LIMITS, max_added_instances=1)
    with pytest.raises(ValidationError):
        # The grammar bound shrinks with the setting, so two boxes no longer parse.
        decide(ledger, verdict_tuple, proposals, reply, single)
    one_box = count_reply(required_total=3, new_boxes=[[500, 480, 600, 580]])
    assert codes_for(ledger, verdict_tuple, proposals, one_box, single) == (
        PlacementCode.COUNT_EXCEEDS_LIMIT.value,
    )


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"new_boxes": [[500, 480, 700, 680]]}, PlacementCode.SCALE_IMPLAUSIBLE),
        ({"new_boxes": [[500, 100, 600, 200]]}, PlacementCode.RELATION_UNSATISFIED),
        ({"new_boxes": [[230, 520, 330, 620]]}, PlacementCode.OCCLUSION_EXCEEDED),
        (
            # The cup would cover the whole small host it stands on.
            {
                "anchor": table_anchor(box=SMALL_HOST),
                "keep": {"k0": {"item": "a wooden table", "boxes": [SMALL_HOST]}},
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
    three = count_ledger("a wooden table, three cups on the table", "three cups")
    ledger, verdict_tuple, proposals = count_case(three)
    # Each new cup covers 20% of the visible cup, together 36%: over the 30% limit.
    stacked = count_reply(required_total=3, new_boxes=[[280, 500, 380, 600], [200, 580, 300, 680]])
    assert codes_for(ledger, verdict_tuple, proposals, stacked) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )
    apart = count_reply(required_total=3, new_boxes=[[280, 500, 380, 600], [500, 480, 600, 580]])
    assert codes_for(ledger, verdict_tuple, proposals, apart) == ()
    # New cups may not hide each other beyond the limit either.
    overlapping = count_reply(
        required_total=3, new_boxes=[[500, 480, 600, 580], [540, 480, 640, 580]]
    )
    assert codes_for(ledger, verdict_tuple, proposals, overlapping) == (
        PlacementCode.OCCLUSION_EXCEEDED.value,
    )


def _two_keep_case() -> tuple[
    RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]
]:
    ledger = make_ledger(
        "a wooden table, a lamp, two cups on the table",
        [
            ("entity", "a wooden table"),
            ("entity", "a lamp"),
            ("count", "two cups"),
            ("relation", "cups on the table"),
        ],
    )
    return ledger, verdicts(SAT, SAT, WRONG, WRONG), {2: add("cup"), 3: add("cup")}


LAMP = [600, 300, 700, 600]


def _two_keep_reply(**changes: Any) -> dict[str, Any]:
    return count_reply(
        keep={
            "k0": {"item": "a wooden table", "boxes": [TABLE]},
            "k1": {"item": "a lamp", "boxes": [LAMP]},
        },
        **changes,
    )


def test_only_the_verified_host_is_exempt_from_the_protected_check() -> None:
    case = _two_keep_case()
    assert HOST_MATCH_MIN_IOU == 0.9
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
    # The kept item's noun phrase must end with the anchor name (Opus N2): a table
    # lamp is a lamp, so naming it as the "table" host exempts nothing.
    lamp_case = make_ledger(
        "a table lamp, two cups on the table",
        [("entity", "a table lamp"), ("count", "two cups"), ("relation", "cups on the table")],
    )
    lamp_reply = count_reply(
        keep={"k0": {"item": "a table lamp", "boxes": [TABLE]}},
        new_boxes=[[400, 480, 500, 580]],
    )
    lamp_verdicts = verdicts(SAT, WRONG, WRONG)
    lamp_proposals = {1: add("cup"), 2: add("cup")}
    assert codes_for(lamp_case, lamp_verdicts, lamp_proposals, lamp_reply) == (
        PlacementCode.TOUCHES_PROTECTED.value,
    )
    # Next to the table is no host relation: touching the kept table is refused.
    beside = make_ledger(
        "a wooden table, a cup next to the table",
        [("entity", "a wooden table"), ("relation", "a cup next to the table")],
    )
    reply = count_reply(
        required_total=1,
        existing_boxes=[],
        visible_count=0,
        anchor=table_anchor(relation="next to", box=[0, 450, 600, 1000]),
        keep={"k0": {"item": "a wooden table", "boxes": [[0, 450, 600, 1000]]}},
        new_boxes=[[550, 600, 650, 700]],
    )
    assert codes_for(beside, verdicts(SAT, MISSING), {1: add("cup")}, reply) == (
        PlacementCode.TOUCHES_PROTECTED.value,
    )


def test_host_overlap_still_counts_against_the_occlusion_limit() -> None:
    ledger, verdict_tuple, proposals = count_case()
    # 28% of a small host: within 0.3, over 0.2.
    small = count_reply(
        anchor=table_anchor(box=[400, 400, 700, 700]),
        keep={"k0": {"item": "a wooden table", "boxes": [[400, 400, 700, 700]]}},
        new_boxes=[[500, 490, 650, 660]],
    )
    assert codes_for(ledger, verdict_tuple, proposals, small) == ()
    strict = replace(LIMITS, max_occlusion_fraction=0.2)
    assert codes_for(ledger, verdict_tuple, proposals, small, strict) == (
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
    # A footprint as large as its small host passes only when occlusion is unbounded.
    covering = count_reply(
        anchor=table_anchor(box=SMALL_HOST),
        keep={"k0": {"item": "a wooden table", "boxes": [SMALL_HOST]}},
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


def test_later_objects_are_checked_against_every_earlier_accepted_one() -> None:
    ledger, verdict_tuple, proposals = cat_case()
    plan = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    )
    group = plan.groups[0]
    other = replace(group, slot=1, target="dog bowl")
    box = (0.6, 0.55, 0.8, 0.8)
    accepted = PlacementDecision(group, None, None, (box,))
    overlapping = PlacementDecision(other, None, None, (box,))
    outcome = finalize_placements(plan, (accepted, overlapping), LIMITS)
    assert [item.code for item in outcome.decisions] == [None, PlacementCode.OCCLUSION_EXCEEDED]
    # A later footprint may not touch an earlier group's kept boxes.
    kept = PlacementDecision(group, None, None, (box,), protected=((0.1, 0.1, 0.3, 0.3),))
    touching = PlacementDecision(other, None, None, ((0.2, 0.2, 0.35, 0.35),))
    outcome = finalize_placements(plan, (kept, touching), LIMITS)
    assert [item.code for item in outcome.decisions] == [None, PlacementCode.TOUCHES_PROTECTED]
    # An earlier footprint may not touch a later group's kept boxes either (Opus F4).
    earlier = PlacementDecision(group, None, None, ((0.2, 0.2, 0.35, 0.35),))
    later = PlacementDecision(
        other, None, None, ((0.6, 0.6, 0.7, 0.7),), protected=((0.1, 0.1, 0.3, 0.3),)
    )
    outcome = finalize_placements(plan, (earlier, later), LIMITS)
    assert [item.code for item in outcome.decisions] == [None, PlacementCode.TOUCHES_PROTECTED]
    apart = replace(later, protected=((0.8, 0.0, 0.9, 0.1),))
    outcome = finalize_placements(plan, (earlier, apart), LIMITS)
    assert [item.code for item in outcome.decisions] == [None, None]
    # Two groups that each cover 20% of the same box cover 40% together.
    shared = (0.4, 0.4, 0.5, 0.5)
    first = PlacementDecision(group, None, None, ((0.48, 0.4, 0.58, 0.5),), occludables=(shared,))
    second = PlacementDecision(other, None, None, ((0.4, 0.48, 0.5, 0.58),), occludables=(shared,))
    outcome = finalize_placements(plan, (first, second), LIMITS)
    assert [item.code for item in outcome.decisions] == [None, PlacementCode.OCCLUSION_EXCEEDED]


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
    one_group = replace(LIMITS, max_placements_per_audit=1)
    assert codes(
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT), proposals=two, limits=one_group
    ) == {
        0: PlacementCode.LIMIT_EXCEEDED,
        2: PlacementCode.LIMIT_EXCEEDED,
    }
    # The model named an object the requirement does not: no call, and the others wait.
    assert codes(proposals={2: add("dog")}) == {2: PlacementCode.TARGET_UNBOUND}
    assert codes(
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT),
        proposals={0: add("bench"), 2: add("tiger")},
    ) == {0: PlacementCode.NOT_ATTEMPTED, 2: PlacementCode.TARGET_UNBOUND}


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


def test_a_forbidden_target_is_refused_without_trusting_the_model() -> None:
    ledger = make_ledger(
        "a bench, a cat, no black cat",
        [("entity", "a bench"), ("entity", "a cat"), ("negative", "no black cat")],
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING, ABSENT),
        proposals={1: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {1: PlacementCode.CONFLICTS_WITH_NEGATION}


@pytest.mark.parametrize(
    "items,code",
    [
        (
            [("entity", "a wooden table"), ("count", "a pair of cups")],
            PlacementCode.COUNT_UNESTABLISHED,
        ),
        (
            [("entity", "a wooden table"), ("relation", "a cup behind the table")],
            PlacementCode.RELATION_UNSUPPORTED,
        ),
        (
            [("entity", "a wooden table"), ("relation", "a cup on the table near the lamp")],
            PlacementCode.RELATION_UNESTABLISHED,
        ),
    ],
)
def test_untrusted_counts_and_relations_route_to_review_before_any_call(
    items: list[tuple[str, str]], code: PlacementCode
) -> None:
    prompt = ", ".join(excerpt for _, excerpt in items)
    ledger = make_ledger(prompt, items)
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING),
        proposals={1: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups and dict(plan.failures) == {1: code}


@pytest.mark.parametrize("count", ["two pairs of cups", "twenty two cups"])
def test_a_compound_quantity_never_becomes_the_trusted_total(count: str) -> None:
    # Sol S1: both phrases once bound a total of 2 and authorized one added cup.
    ledger = make_ledger(count, [("count", count)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(WRONG),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


def test_a_count_of_another_noun_phrase_never_sets_the_total() -> None:
    # Opus F1: "two cat bowls" once made the deterministic layer demand two cats.
    ledger = make_ledger("a cat, two cat bowls", [("entity", "a cat"), ("count", "two cat bowls")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}
    # A count of exactly the target's noun phrase still binds the total, whether it is
    # in the group or only elsewhere in the ledger.
    ledger = make_ledger("a cat, two cats", [("entity", "a cat"), ("count", "two cats")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, WRONG),
        proposals={0: add("cat"), 1: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert [group.required_total for group in plan.groups] == [2]
    ledger = make_ledger(
        "a cat on the sofa, two cats", [("relation", "a cat on the sofa"), ("count", "two cats")]
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert [group.required_total for group in plan.groups] == [2]
    # A count that shares no word with the target is about something else.
    ledger = make_ledger("a cat, two dogs", [("entity", "a cat"), ("count", "two dogs")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert [group.required_total for group in plan.groups] == [1]


@pytest.mark.parametrize(
    "kind", ["entity", "attribute", "identity", "count", "relation", "event", "global"]
)
@pytest.mark.parametrize(
    "count,target,expected",
    [
        ("two red cups", "cup", None),
        ("two red cups", "red cup", 2),
        ("two cups", "cup", 2),
        ("TWO cups", "cup", 2),
        ("two\u00a0cups", "cup", 2),
        ("\uff34\uff37\uff2f \uff23\uff35\uff30\uff33", "cup", 2),
        ("two cup handles", "cup", None),
        ("two dogs", "cup", 1),
    ],
)
def test_outside_quantity_requires_exact_target_noun_phrase(
    kind: str, count: str, target: str, expected: int | None
) -> None:
    """OPUS55 N5: a head match alone cannot bind an outside COUNT (or other kind)."""
    entity = f"a {target}"
    ledger = make_ledger(f"{entity}, {count}", [("entity", entity), (kind, count)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add(target)},
        policy=approved(),
        limits=LIMITS,
    )
    if expected is None:
        assert not plan.groups
        assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}
    else:
        assert not plan.failures
        assert [group.required_total for group in plan.groups] == [expected]


@pytest.mark.parametrize("kind", ["entity", "attribute", "identity", "count", "relation"])
def test_in_group_quantity_requires_exact_target_phrase(kind: str) -> None:
    text = "two red cups"
    ledger = make_ledger(text, [(kind, text)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


@pytest.mark.parametrize(
    "count,target",
    [
        ("< exactly 3 cats", "cat"),
        ("> exactly 2 cats", "cat"),
        ("~ exactly 2 cats", "cat"),
        ("\u2265 exactly 2 cats", "cat"),
        ("\u2212 exactly 2 cats", "cat"),
        ("> 2 cups", "cup"),
        ("~ 3 dogs", "dog"),
        ("at most 3 cats", "cat"),
        ("up to 3 cats", "cat"),
        ("under 3 cats", "cat"),
        ("unknown exactly 3 cats", "cat"),
    ],
)
def test_unknown_quantity_prefix_cannot_authorize_an_edit(count: str, target: str) -> None:
    ledger = make_ledger(count, [("count", count)])
    answers = verdicts(WRONG)
    proposals = {0: add(target)}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}
    outcome = finalize_placements(plan, (), LIMITS)
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        count,
    )
    assert not reconcile_audit_plan(ledger, audit).edit_authorized
    assert outcome.review_reason_codes() == (PlacementCode.COUNT_UNESTABLISHED.value,)


@pytest.mark.parametrize(
    "text,kind,expected",
    [
        ("a cup and a saucer", "entity", 1),
        ("tw\u200do cups", "entity", 1),
        ("two\u200b cups", "entity", None),
        ("\uff34\uff37\uff2f cups", "entity", 2),
        ("\uff34\uff37\uff2f \uff23\uff35\uff30\uff33", "entity", 2),
        ("tw\u043e cups", "entity", 1),
        ("tw\u200do cups", "count", None),
        ("two\u200b cups", "count", None),
        ("\uff34\uff37\uff2f cups", "count", 2),
        ("\uff34\uff37\uff2f \uff23\uff35\uff30\uff33", "count", 2),
        ("tw\u043e cups", "count", None),
    ],
)
def test_review_quantity_detection_residuals_are_explicit(
    text: str, kind: str, expected: int | None
) -> None:
    ledger = make_ledger(text, [(kind, text)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    if expected is None:
        assert not plan.groups
        assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}
    else:
        assert [group.required_total for group in plan.groups] == [expected]


@pytest.mark.parametrize(
    "items,target,indices,expected",
    [
        (
            [("entity", "a cup"), ("attribute", "one cup is red"), ("count", "two cups")],
            "cup",
            {0},
            None,
        ),
        (
            [
                ("entity", "a two-story house"),
                ("entity", "a balcony"),
                ("relation", "a balcony on the house"),
            ],
            "balcony",
            {1, 2},
            1,
        ),
        (
            [("entity", "a two-story house"), ("relation", "a balcony on the two-story house")],
            "balcony",
            {1},
            None,
        ),
        (
            [
                ("count", "Exactly three children"),
                ("event", "The three children are playing together."),
            ],
            "children",
            {0, 1},
            3,
        ),
    ],
)
def test_review_conflict_and_c02_c05_binding_probes_are_tracked(
    items: list[tuple[str, str]], target: str, indices: set[int], expected: int | None
) -> None:
    ledger = make_ledger(", ".join(text for _, text in items), items)
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(*(MISSING if i in indices else SAT for i in range(len(items)))),
        proposals={i: add(target) for i in indices},
        policy=approved(),
        limits=replace(LIMITS, max_added_instances=3),
    )
    if expected is None:
        assert not plan.groups
        assert dict(plan.failures) == dict.fromkeys(indices, PlacementCode.COUNT_UNESTABLISHED)
    else:
        assert not plan.failures
        assert [group.required_total for group in plan.groups] == [expected]


@pytest.mark.parametrize("case,target", [("C02", "balcony"), ("C05", "children"), ("C05", "child")])
def test_review_c02_c05_synthetic_edits_and_irregular_plural(case: str, target: str) -> None:
    """Synthetic geometry only; preserve the reachable paths.

    Since A9 the closed irregular list binds ``child`` to the ``children`` count, so the
    singular target places the same three children instead of refusing as unbound.
    """
    if case == "C02":
        items = [
            ("entity", "a two-story lakeside house"),
            ("entity", "a balcony"),
            ("relation", "a balcony on the house"),
        ]
        keep_box = [100, 100, 900, 900]
        new_boxes = [[500, 600, 700, 700]]
        anchor = {"name": "house", "relation": "on", "keep_item": "k0", "box": keep_box}
    else:
        items = [
            ("entity", "an empty yard"),
            ("count", "Exactly three children"),
            ("event", "The three children are playing together."),
        ]
        keep_box = [0, 800, 1000, 1000]
        new_boxes = [[100, 100, 200, 200], [400, 100, 500, 200], [700, 100, 800, 200]]
        anchor = None
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items)
    answers = verdicts(SAT, MISSING, MISSING)
    proposals = {1: add(target), 2: add(target)}
    limits = replace(LIMITS, max_added_instances=3)
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=limits
    )
    assert not plan.failures
    assert [(group.indices, group.required_total) for group in plan.groups] == [
        ((1, 2), len(new_boxes))
    ]
    raw: dict[str, Any] = {
        "object": target,
        "required_total": len(new_boxes),
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "keep": {"k0": {"item": items[0][1], "boxes": [keep_box]}},
        "new_boxes": new_boxes,
        "status": "proposed",
    }
    if anchor is not None:
        raw["anchor"] = anchor
    outcome = decide(ledger, answers, proposals, raw, limits)
    assert outcome.review_reason_codes() == ()
    assert [len(item.new_boxes) for item in outcome.accepted()] == [len(new_boxes)]
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    assert reconcile_audit_plan(ledger, audit).edit_authorized


@pytest.mark.parametrize(
    "text",
    [
        "two cups and a cup",
        "two cups, minus a cup",
        "two cups along with a cup",
        "two cups then remove a cup",
        "two cups, then remove a cup",
        "two cups doubled",
        "two cups, doubled",
        "two cups are absent",
        "two cups are forbidden",
        "two cups hardly",
        "two cups, hardly",
        "two cups on the table doesn 't belong here",
        "two cups on the table does n't belong here",
        "two cups on the table are n \u2019 t allowed",
        "two cups on the table are n\u200bt allowed",
        "two cups on the table are n\u200b\u2019t allowed",
        "two cups are what we don\u00b4t want",
        "two cups on the table arent allowed",
        "two cups on the table dont belong here",
        "two cups are present mystery",
        "two cups are playing together mystery",
        "two cups on the table mystery",
        "two cups on the table are present",
        "two cups;",
        "two cups!",
        "two cups..",
        "two cups or so",
        "two cups, tops",
        "two cups, max",
        "there there there two cups",
        "with and the two cups",
    ],
)
def test_closed_count_review_forms_are_unestablished(text: str) -> None:
    """Both Attempt 5 reports: unknown suffixes and punctuation must fail closed."""
    assert trusted_count(text, "cup", entity_names=("table",)) is None
    ledger = make_ledger(text, [("count", text)], max_excerpt_units=16)
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING),
        proposals={0: add("cup")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


@pytest.mark.parametrize(
    "text,target,entities,expected",
    [
        ("TWO cups", "cup", (), 2),
        ("\uff34\uff37\uff2f cups", "cup", (), 2),
        ("\uff12 cups", "cup", (), 2),
        ("EXACTLY THREE children ARE PRESENT.", "children", (), 3),
        ("The three children are playing together.", "children", (), 3),
        ("two cups on the table", "cup", ("table",), 2),
        ("two cups on the wooden table.", "cup", ("wooden table",), 2),
        ("two red cups on the table", "red cup", ("table",), 2),
        ("two red cups on the table", "cup", ("table",), None),
        ("two cups on the table", "cup", (), None),
        ("two cups on the table", "cup", ("table lamp",), None),
        ("two cups on the table", "cup", ("wooden table",), None),
        ("two cups on a table", "cup", ("table",), None),
        ("two cups in the table", "cup", ("table",), None),
        ("two cups beside the table", "cup", ("table",), None),
        ("two cups . mystery", "cup", (), None),
        ("two cups on the table lamp", "cup", ("table",), None),
        ("two cups on the table and a cup", "cup", ("table",), None),
        ("two cups on the table arent allowed", "cup", ("table",), None),
        ("two cups on the table on the table", "cup", ("table",), None),
        ("two billion cups", "billion cup", (), None),
        ("two trillion cups", "trillion cup", (), None),
        ("two three cups", "three cup", (), None),
        ("two many cups", "many cup", (), None),
    ],
)
def test_closed_count_normalization_and_tails(
    text: str, target: str, entities: tuple[str, ...], expected: int | None
) -> None:
    assert trusted_count(text, target, entity_names=entities) == expected


@pytest.mark.parametrize("case_id,target", [("C02", "balcony"), ("C05", "children")])
def test_closed_count_real_fixture_requirements_authorize_synthetic_placement(
    case_id: str, target: str
) -> None:
    """Use real requirement texts; verdicts, images and placement remain CPU doubles."""
    fixture = yaml.safe_load((ROOT / "configs/evaluation/sprint4-cases.yaml").read_text())
    case = next(item for item in fixture["cases"] if item["case_id"] == case_id)
    items = [(item["kind"], item["text"]) for item in case["requirements"]]
    prompt = " ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=16)
    answers = verdicts(MISSING, SAT, SAT) if case_id == "C02" else verdicts(MISSING, MISSING, SAT)
    proposals = {0: add(target)} if case_id == "C02" else {0: add(target), 1: add(target)}
    boxes = [[100, 100, 200, 200]]
    if case_id == "C05":
        boxes += [[400, 100, 500, 200], [700, 100, 800, 200]]
    raw: dict[str, Any] = {
        "object": target,
        "required_total": len(boxes),
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "new_boxes": boxes,
        "status": "proposed",
    }
    if case_id == "C02":
        raw["keep"] = {"k0": {"item": items[1][1], "boxes": [[0, 800, 1000, 1000]]}}
    outcome = decide(ledger, answers, proposals, raw, replace(LIMITS, max_added_instances=3))
    assert not outcome.review_reason_codes()
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    assert reconcile_audit_plan(ledger, audit).edit_authorized


def _assert_a7_reconciliation(
    text: str,
    *,
    target: str = "cup",
    kind: str = "count",
    entity: str | None = None,
    negative: str | None = None,
    total: int = 2,
    expected: PlacementCode | None = PlacementCode.COUNT_UNESTABLISHED,
) -> None:
    """Exercise planning and hostile reply revalidation through actual reconciliation."""
    prompt = text if negative is None else f"{text}, {negative}"
    items = [(kind, text)]
    if entity is not None:
        if entity not in prompt:
            prompt = f"{prompt}, {entity}"
        items.append(("entity", entity))
    if negative is not None:
        items.append(("negative", negative))
    ledger = make_ledger(prompt, items, max_excerpt_units=24)
    index = next(i for i, item in enumerate(ledger.requirements) if item.text == text)
    keeps = tuple(i for i, item in enumerate(ledger.requirements) if item.text == entity)
    forbidden = tuple(i for i, item in enumerate(ledger.requirements) if item.text == negative)
    answers = verdicts(
        *(
            MISSING if i == index else ABSENT if i in forbidden else SAT
            for i in range(len(ledger.requirements))
        )
    )
    proposals = {index: add(target)}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    # A refused plan gets a caller-supplied group to check deterministic revalidation too.
    group = (
        plan.groups[0]
        if plan.groups
        else PlacementGroup(
            slot=0,
            target=target,
            indices=(index,),
            keep_indices=keeps,
            forbidden_indices=forbidden,
            required_total=total,
            visible_keep_indices=keeps,
        )
    )
    raw: dict[str, Any] = {
        "object": target,
        "required_total": total,
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "status": "proposed",
        "new_boxes": [[100, 100, 200, 200], [400, 100, 500, 200]][:total],
    }
    if keeps:
        raw["keep"] = {"k0": {"item": entity, "boxes": [[0, 800, 1000, 1000]]}}
    if forbidden:
        raw["forbidden_conflict"] = "none"
    reply = parse_placement_reply(ledger, group, LIMITS, raw)
    decision = validate_placement(ledger, group, reply, LIMITS)
    outcome = finalize_placements(plan, (decision,), LIMITS)
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    authorized = reconcile_audit_plan(ledger, audit).edit_authorized
    assert decision.code is expected
    assert authorized is (expected is None)
    if expected is None:
        assert group.required_total == total and outcome.accepted() and audit.edits
        assert not plan.failures
    else:
        assert dict(plan.failures) == {index: expected}
        assert not plan.groups and not outcome.accepted() and not audit.edits


@pytest.mark.parametrize("kind", ["entity", "attribute", "identity"])
@pytest.mark.parametrize(
    "quantity,total,expected",
    [
        pytest.param("\u2161", 1, PlacementCode.COUNT_UNESTABLISHED, id="roman-upper"),
        pytest.param("\u2171", 1, PlacementCode.COUNT_UNESTABLISHED, id="roman-lower"),
        pytest.param("\u2461", 2, None, id="circled-digit"),
        pytest.param("\u00b2", 2, None, id="superscript-digit"),
    ],
)
def test_a7_numeric_classes_reconcile(
    kind: str, quantity: str, total: int, expected: PlacementCode | None
) -> None:
    _assert_a7_reconciliation(f"{quantity} cups", kind=kind, total=total, expected=expected)


@pytest.mark.parametrize(
    "suffix",
    [
        "cannot exist",
        "arent allowed",
        "dont belong here",
        "shouldnt exist",
        "can exist",
        "must exist",
        "is absent",
        "never exists",
        "nor saucer",
        "with saucer",
        "plus cup",
        "minus cup",
        "except cup",
        "each cup",
        "two cups",
        "them",
        "who exists",
        "cup2",
        "cup-cup",
        "the table",
    ],
)
@pytest.mark.parametrize("slot", ["proposal", "location"])
def test_a7_nominal_function_classes_reconcile(suffix: str, slot: str) -> None:
    if slot == "proposal":
        _assert_a7_reconciliation(f"two cups {suffix}", target=f"cup {suffix}")
    else:
        entity = f"the table {suffix}"
        _assert_a7_reconciliation(f"two cups on {entity}", entity=entity)


@pytest.mark.parametrize("slot", ["proposal", "location"])
@pytest.mark.parametrize(
    "extra,expected", [("", None), ("large ", PlacementCode.COUNT_UNESTABLISHED)]
)
def test_a7_nominal_length_boundary_reconciles(
    slot: str, extra: str, expected: PlacementCode | None
) -> None:
    modifiers = f"{extra}small red antique ceramic"
    if slot == "proposal":
        _assert_a7_reconciliation(
            f"two {modifiers} cups", target=f"the {modifiers} cup", expected=expected
        )
    else:
        entity = f"the {modifiers} table"
        _assert_a7_reconciliation(f"two cups on {entity}", entity=entity, expected=expected)


@pytest.mark.parametrize("target", ["cup cannot exist", "cup and saucer", "the the cup", "cup2"])
def test_a7_non_nominal_default_one_reconciles(target: str) -> None:
    _assert_a7_reconciliation(target, target=target, kind="entity", total=1)


@pytest.mark.parametrize("entity", ["the table with saucer", "the table is absent"])
def test_a7_entity_certification_never_uses_a_truncated_prefix(entity: str) -> None:
    _assert_a7_reconciliation("two cups on the table", entity=entity)


@pytest.mark.parametrize(
    "text,target,negative",
    [
        ("2 cups", "cup", "no cups"),
        ("\uff12 cups", "cup", "no cups"),
        ("\uff12 cups", "cup", "no \uff43\uff55\uff50\uff53"),
        ("2 cups", "cup", "no c\uff55p\uff53"),
        ("\uff12 \uff23\uff35\uff30\uff33", "\uff23\uff35\uff30", "NO CUPS"),
        ("2 cups", "\uff43up", "no \uff43u\uff50s"),
    ],
)
def test_a7_negative_normalization_reconciles(text: str, target: str, negative: str) -> None:
    _assert_a7_reconciliation(
        text, target=target, negative=negative, expected=PlacementCode.CONFLICTS_WITH_NEGATION
    )


def test_closed_count_refusal_survives_the_entire_placement_pipeline() -> None:
    """A stale previously valid group and a schema-valid reply cannot bypass the grammar."""
    good = make_ledger("two cups", [("count", "two cups")])
    answers, proposals = verdicts(MISSING), {0: add("cup")}
    prior = placement_groups(
        ledger=good, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    group = prior.groups[0]
    text = "two cups on the table aren\u02bct allowed"
    ledger = make_ledger(text, [("count", text)], max_excerpt_units=16)
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}
    reply = parse_placement_reply(
        ledger,
        group,
        LIMITS,
        {
            "object": "cup",
            "required_total": 2,
            "visible_count": 0,
            "existing_boxes": [],
            "scene_objects": [],
            "new_boxes": [[100, 100, 200, 200], [400, 100, 500, 200]],
            "status": "proposed",
        },
    )
    decision = validate_placement(ledger, group, reply, LIMITS)
    assert decision.code is PlacementCode.COUNT_UNESTABLISHED
    outcome = finalize_placements(plan, (decision,), LIMITS)
    assert not outcome.accepted()
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        text,
    )
    assert not audit.edits
    assert not reconcile_audit_plan(ledger, audit).edit_authorized


def test_a_comparator_count_has_no_exact_total() -> None:
    # Opus F1: "more than two cats" once bound exactly 2.
    ledger = make_ledger("more than two cats on the sofa", [("count", "more than two cats")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING),
        proposals={0: add("cats")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


@pytest.mark.parametrize(
    "count",
    [">2 cats", "<3 cats", "~2 cats", "\u22652 cats", "+2 cats", "#2 cats", "with >2 cats"],
)
def test_a_symbol_on_the_number_leaves_the_total_unestablished(count: str) -> None:
    # Opus F1 (attempt 3): "<3 cats" with one cat visible once demanded exactly three
    # and accepted two added cats. The total is now refused before any call.
    ledger = make_ledger(f"a sofa, {count} on the sofa", [("entity", "a sofa"), ("count", count)])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, WRONG),
        proposals={1: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {1: PlacementCode.COUNT_UNESTABLISHED}


def test_a_number_in_any_group_requirement_binds_the_total() -> None:
    # Opus R1 (attempt 3): an ENTITY "two cups" with no cup visible once planned one cup.
    ledger = make_ledger(
        "a wooden table, two cups on the table",
        [("entity", "a wooden table"), ("entity", "two cups"), ("relation", "cups on the table")],
    )
    verdict_tuple = verdicts(SAT, MISSING, MISSING)
    proposals = {1: add("cup"), 2: add("cup")}
    plan = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    )
    assert [group.required_total for group in plan.groups] == [2]
    two = count_reply(
        existing_boxes=[], visible_count=0, new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]]
    )
    outcome = decide(ledger, verdict_tuple, proposals, two)
    assert outcome.review_reason_codes() == ()
    assert [len(item.new_boxes) for item in outcome.accepted()] == [2]
    one = count_reply(existing_boxes=[], visible_count=0)
    assert codes_for(ledger, verdict_tuple, proposals, one) == (
        PlacementCode.COUNT_INCONSISTENT.value,
    )
    # A satisfied requirement of another kind that counts the target binds it too.
    ledger = make_ledger(
        "a cat on the sofa, two cats", [("relation", "a cat on the sofa"), ("entity", "two cats")]
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert [group.required_total for group in plan.groups] == [2]


@pytest.mark.parametrize(
    "items,group",
    [
        # Two totals for the same target conflict, inside the group or across it.
        ([("entity", "two cups"), ("count", "three cups")], {0, 1}),
        ([("entity", "two cups"), ("count", "three cups")], {0}),
        # A group requirement counts another noun phrase, or a quantity is malformed.
        ([("entity", "a cup next to two plates"), ("entity", "a saucer")], {0}),
        ([("attribute", "~2 red cups"), ("entity", "a saucer")], {0}),
        ([("relation", "a pair of cups on the table"), ("entity", "a saucer")], {0}),
    ],
)
def test_an_unbound_or_conflicting_quantity_leaves_the_total_unestablished(
    items: list[tuple[str, str]], group: set[int]
) -> None:
    ledger = make_ledger(", ".join(excerpt for _, excerpt in items), items)
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(*(MISSING if index in group else SAT for index in range(len(items)))),
        proposals={index: add("cup") for index in group},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == dict.fromkeys(group, PlacementCode.COUNT_UNESTABLISHED)


def test_the_object_to_add_must_be_the_subject_of_its_relation() -> None:
    ledger = make_ledger(
        "a dog, the dog is left of the cat",
        [("entity", "a dog"), ("relation", "the dog is left of the cat")],
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING),
        proposals={1: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {1: PlacementCode.RELATION_UNESTABLISHED}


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
        {"max_placements_per_audit": MAX_PLACEMENT_GROUPS + 1},
        {"max_added_instances": True},
        {"max_schema_repairs": 2},
        {"min_box_area_fraction": 0.3},
        {"max_occlusion_fraction": math.nan},
        {"min_host_contact_fraction": 0.0},
        {"max_adjacency_gap_fraction": 1.5},
        {"max_instance_scale_ratio": 0.5},
        {"request_timeout_seconds": math.inf},
    ):
        with pytest.raises(ValueError):
            replace(LIMITS, **changes)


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
        placement=limits,
    )


def _invocation(root: Path, policy: CorrectionPolicy, name: str = "placement-audit") -> Any:
    request, source = request_and_source(root, name)
    request = request.model_copy(update={"original_prompt": CAT_PROMPT, "policy": policy})
    return AuditInvocation(
        request=request, source_image=source, trusted_requirement_ledger=cat_ledger()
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
            "scope": "add_missing_object",
            "target": target,
            "operation": "none",
        }
    }
    return [json.dumps(observed), json.dumps(proposed)]


def test_service_spends_one_placement_call_with_its_own_timeout(project_tmp: Path) -> None:
    transport = ScriptedTransport([*_scripted_cat_calls(), json.dumps(cat_reply())])
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 3
    assert transport.calls[0]["timeout_seconds"] == 60.0
    assert transport.calls[2]["timeout_seconds"] == LIMITS.request_timeout_seconds
    assert transport.calls[2]["response_schema"]["properties"]["object"]["const"] == "cat"
    assert "scene_objects" in transport.calls[2]["response_schema"]["required"]
    assert execution.plan.recommendation is Recommendation.EDIT
    assert execution.review_reason_codes == ()
    assert len(execution.raw_response_artifacts) == 3
    assert execution.qwen_live_receipt is not None
    assert (
        execution.qwen_live_receipt.response_sha256 == execution.raw_response_artifacts[-1].sha256
    )


def test_service_spends_no_call_on_an_unbound_target(project_tmp: Path) -> None:
    transport = ScriptedTransport(_scripted_cat_calls(target="dog"))
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )
    assert len(transport.calls) == 2
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.TARGET_UNBOUND.value,)


def _repair_envelope(payload: dict[str, Any]) -> str:
    return json.dumps({"repair_status": "repaired", "repaired": payload, "reason": "Added status."})


def test_one_bounded_schema_repair_recovers_a_structural_slip(project_tmp: Path) -> None:
    broken = cat_reply()
    del broken["scene_objects"]
    transport = ScriptedTransport(
        [*_scripted_cat_calls(), json.dumps(broken), _repair_envelope(cat_reply())]
    )
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 4
    assert transport.calls[3]["timeout_seconds"] == LIMITS.request_timeout_seconds
    assert execution.plan.recommendation is Recommendation.EDIT
    assert len(execution.raw_response_artifacts) == 4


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
        _invocation(project_tmp, approved(max_extra_vlm_calls=policy_calls))
    )

    assert len(transport.calls) == 3
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)
    assert len(execution.raw_response_artifacts) == 3


def test_failed_repair_routes_to_review_and_keeps_both_replies(project_tmp: Path) -> None:
    broken = cat_reply()
    del broken["status"]
    transport = ScriptedTransport(
        [*_scripted_cat_calls(), json.dumps(broken), _repair_envelope(broken)]
    )
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 4
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)
    assert len(execution.raw_response_artifacts) == 4


def _bench_and_cat_calls() -> tuple[list[str], dict[str, Any]]:
    observed = json.loads(_scripted_cat_calls()[0])
    observed["r0"].update(evidence="No bench.", answer="no - missing")
    proposed = json.loads(_scripted_cat_calls()[1])
    proposed["r0"] = {
        "requirement": "a bench",
        "instruction": "Add a park bench.",
        "scope": "add_missing_object",
        "target": "bench",
        "operation": "none",
    }
    bench = {
        "object": "bench",
        "required_total": 1,
        "existing_boxes": [],
        "visible_count": 0,
        "keep": {"k0": {"item": "a cat", "boxes": []}},
        "scene_objects": [],
        "forbidden_conflict": "none",
        "new_boxes": [BENCH],
        "status": "proposed",
    }
    return [json.dumps(observed), json.dumps(proposed)], bench


def test_repairs_share_the_request_extra_call_budget_across_objects(project_tmp: Path) -> None:
    audit_calls, bench = _bench_and_cat_calls()
    broken_bench = {key: value for key, value in bench.items() if key != "status"}
    broken_cat = cat_reply()
    del broken_cat["status"]
    transport = ScriptedTransport(
        [
            *audit_calls,
            json.dumps(broken_bench),
            _repair_envelope(bench),
            json.dumps(broken_cat),
            _repair_envelope(cat_reply()),
        ]
    )
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    # The single extra call repaired the bench; the cat had no repair left.
    assert len(transport.calls) == 5
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)


def test_a_failed_repair_also_spends_the_shared_extra_call(project_tmp: Path) -> None:
    audit_calls, bench = _bench_and_cat_calls()
    broken_bench = {key: value for key, value in bench.items() if key != "status"}
    broken_cat = cat_reply()
    del broken_cat["status"]
    transport = ScriptedTransport(
        [
            *audit_calls,
            json.dumps(broken_bench),
            _repair_envelope(broken_bench),
            json.dumps(broken_cat),
            _repair_envelope(cat_reply()),
        ]
    )
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    # The bench's failed repair used the only extra call, so the cat gets none.
    assert len(transport.calls) == 5
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)
    assert len(execution.raw_response_artifacts) == 5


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
            _invocation(project_tmp, approved(max_extra_vlm_calls=1))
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
    ledger = cup_ledger()
    assert [item.text for item in ledger.requirements] == [
        "a wooden table",
        "a cup",
        "a cup on the table",
    ]
    verdict_tuple = verdicts(SAT, MISSING, MISSING)
    proposals = {1: add("cup"), 2: add("cup")}
    policy = approved()
    plan = placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=policy, limits=LIMITS
    )
    # The decision is constructed directly so the box fits the 8x8 support fixture.
    decision = PlacementDecision(
        plan.groups[0], None, PlacementAnchor("table", "on", (0.0, 0.5, 1.0, 1.0)), (placement_box,)
    )
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdict_tuple,
        proposals=proposals,
        placements=finalize_placements(plan, (decision,), LIMITS),
    )
    audit = validate_plan(payload, CUP_PROMPT, policy)
    provenance = ReviewedPlanProvenance(
        replay_id="replay-c2",
        plan_id="plan-c2",
        evidence_source=PlannerEvidenceSource.QWEN_LIVE,
        planner_provider_id="qwen-local",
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
    )


ON_TABLE = (0.25, 0.375, 0.625, 0.75)  # 3 x 3 = 9 pixels on the 8 x 8 fixture
# dev.yaml's configured placement_planning.min_host_contact_fraction.
DEV_HOST_CONTACT = 0.2


def _assemble(
    placement_box: tuple[float, float, float, float],
    mask: MaskTransport,
    executor: SamExecutor,
    contact: float | None = DEV_HOST_CONTACT,
) -> Any:
    return assemble_correction_pipeline_input(
        _support_request(placement_box, mask),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        min_host_contact_fraction=contact,
    )


def test_native_mask_editor_gets_only_the_placement_footprint() -> None:
    executor = SamExecutor((_mask((0, 4, 8, 8)),))
    work = _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, executor)

    assert work.support_status is SupportStatus.READY and executor.calls == 1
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
        "Future footprint for the added cup, in the center of the image, on the table."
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
    # At the safety floor the 11% contact passes; any value above 11% refuses it.
    assert MIN_HOST_SUPPORT_FRACTION == 0.1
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


@pytest.mark.parametrize("contact", [0.05, 0.0, 1.5, True, math.nan])
def test_host_contact_below_the_safety_floor_is_refused(contact: Any) -> None:
    with pytest.raises(ValueError, match="host contact fraction"):
        _assemble(ON_TABLE, MaskTransport.NATIVE_MASK, SamExecutor(()), contact)
    with pytest.raises(ValueError, match="host contact fraction is invalid"):
        replace(LIMITS, min_host_contact_fraction=contact)


def test_reviewed_composer_passes_its_configured_host_contact() -> None:
    from image_correction.correction_composition import ReviewedCorrectionComposer

    def compose(contact: float | None) -> Any:
        composer = ReviewedCorrectionComposer(
            route_resolver=lambda _capabilities: None,
            sam_executor=SamExecutor((_mask((2, 3, 3, 4)),)),
            min_host_contact_fraction=contact,
        )
        return composer.compose(
            "execution-c2", _support_request(ON_TABLE, MaskTransport.NATIVE_MASK)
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


EXAMPLE_PROFILE = "configs/external-qwen.example.yaml"
CORRECTION_PROFILE = "configs/services/correction.example.yaml"


def _example_payload(path: str = EXAMPLE_PROFILE) -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def _raw(relative: str) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load((ROOT / relative).read_text(encoding="utf-8")))


def test_profiles_declare_placement_and_dev_enables_it_conservatively() -> None:
    for path in (EXAMPLE_PROFILE, CORRECTION_PROFILE):
        settings = load_runtime_settings(path, ROOT).settings
        assert settings.placement_planning is not None and settings.placement_planning.enabled
        # Placement edits still need trusted approval; the examples keep review.
        assert settings.policy.placement_approval == "review_required"
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert dev.placement_planning is not None
    assert dev.placement_planning.model_dump() == {
        "enabled": True,
        "max_placements_per_audit": 1,
        "max_added_instances": 2,
        "min_box_area_fraction": 0.002,
        "max_box_area_fraction": 0.25,
        "max_occlusion_fraction": 0.2,
        "min_host_contact_fraction": 0.2,
        "max_adjacency_gap_fraction": 0.05,
        "max_instance_scale_ratio": 3.0,
        "max_schema_repairs": 1,
        "request_timeout_seconds": 90.0,
    }
    # approved_scope is enabled only after the PM's live grounding check (decision 124b).
    assert dev.policy.placement_approval == "review_required"
    production = load_runtime_settings("configs/linux-h200.yaml", ROOT).settings
    assert production.placement_planning is None
    assert "placement_planning" not in production.model_dump(mode="json")


def test_every_correction_profile_declares_the_placement_key() -> None:
    profiles = [
        path
        for path in sorted((ROOT / "configs").rglob("*.yaml"))
        if path.parent.name not in {"evaluation", "hosts"} and not path.name.endswith(".local.yaml")
    ]
    checked = 0
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("service_profile") in {None, "correction"}:
            assert "placement_planning" in raw, path.name
            checked += 1
        # No tracked profile approves placement edits before the live grounding check.
        assert (raw.get("policy") or {}).get("placement_approval") != "approved_scope", path.name
    assert checked >= 20


def _write_profile(root: Path, relative: str, payload: dict[str, Any]) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return relative


@pytest.mark.parametrize("profile", ["configs/dev.yaml", CORRECTION_PROFILE])
def test_omitting_the_placement_key_fails_at_load(tmp_path: Path, profile: str) -> None:
    payload = _raw(profile)
    del payload["placement_planning"]
    relative = _write_profile(tmp_path, "configs/placement-copy.yaml", payload)
    with pytest.raises(ConfigurationError, match="placement_planning explicitly"):
        load_runtime_settings(relative, tmp_path)


def test_placement_worst_case_must_fit_the_planning_stage_deadline() -> None:
    payload = _example_payload(CORRECTION_PROFILE)
    service = payload["correction"]["service"]
    placement = payload["placement_planning"]
    assert service["planning_timeout_seconds"] == 240.0
    # 2 objects x (1 call + 1 repair) x 60 s = 240 s: exactly the stage budget.
    assert (placement["max_placements_per_audit"], placement["request_timeout_seconds"]) == (
        2,
        60.0,
    )
    assert RuntimeSettings.model_validate(payload).placement_planning is not None
    for change in (
        {"request_timeout_seconds": 61.0},
        {"max_placements_per_audit": 3},
    ):
        broken = copy.deepcopy(payload)
        broken["placement_planning"].update(change)
        with pytest.raises(ValueError, match="planning stage deadline"):
            RuntimeSettings.model_validate(broken)
    # Without a repair the same 120 s call fits: the bound counts repairs.
    no_repair = copy.deepcopy(payload)
    no_repair["placement_planning"].update(max_schema_repairs=0, request_timeout_seconds=120.0)
    assert RuntimeSettings.model_validate(no_repair).placement_planning is not None
    tighter = copy.deepcopy(payload)
    tighter["correction"]["service"]["planning_timeout_seconds"] = 239.0
    with pytest.raises(ValueError, match="planning stage deadline"):
        RuntimeSettings.model_validate(tighter)


@pytest.mark.parametrize(
    "field,value",
    [
        ("enabled", False),
        ("max_placements_per_audit", 3),
        ("max_added_instances", 5),
        ("min_box_area_fraction", 0.01),
        ("max_box_area_fraction", 0.4),
        ("max_occlusion_fraction", 0.1),
        ("min_host_contact_fraction", 0.5),
        ("max_adjacency_gap_fraction", 0.1),
        ("max_instance_scale_ratio", 2.0),
        ("max_schema_repairs", 0),
        ("request_timeout_seconds", 45.0),
    ],
)
def test_each_placement_setting_is_overridable_and_reaches_the_limits(
    field: str, value: object
) -> None:
    payload = _example_payload()
    assert payload["placement_planning"][field] != value
    payload["placement_planning"][field] = value
    settings = RuntimeSettings.model_validate(payload)
    assert settings.placement_planning is not None
    assert getattr(settings.placement_planning, field) == value
    limits = placement_limits_from_settings(settings.placement_planning)
    if field == "enabled":
        assert limits is None
    else:
        assert limits is not None and getattr(limits, field) == value


@pytest.mark.parametrize(
    "change,message",
    [
        ({"min_box_area_fraction": 0.3}, "minimum box area"),
        ({"max_schema_repairs": 2}, "less than or equal"),
        ({"max_placements_per_audit": 9}, "less than or equal"),
        ({"request_timeout_seconds": 121.0}, "vision request timeout"),
        ({"max_occlusion_fraction": "0.3"}, "valid number"),
    ],
)
def test_invalid_placement_settings_fail_validation(
    change: dict[str, object], message: str
) -> None:
    payload = _example_payload()
    payload["placement_planning"].update(change)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_placement_profile_must_be_explicit_and_needs_the_observation_audit() -> None:
    payload = _example_payload()
    missing = copy.deepcopy(payload)
    del missing["placement_planning"]["max_occlusion_fraction"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(missing)
    legacy = copy.deepcopy(payload)
    legacy["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    with pytest.raises(ValueError, match="observation-first"):
        RuntimeSettings.model_validate(legacy)


def test_null_placement_block_keeps_older_profile_dumps_unchanged() -> None:
    payload = _example_payload()
    payload["placement_planning"] = None
    settings = RuntimeSettings.model_validate(payload)
    assert settings.placement_planning is None
    assert "placement_planning" not in settings.model_dump(mode="python")
    assert placement_limits_from_settings(settings.placement_planning) is None
    # The profile serializer, unlike the hash dump, keeps the declaration.
    assert runtime_settings_profile_payload(settings)["placement_planning"] is None


def _round_trip_profiles() -> list[str]:
    profiles = []
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        if path.parent.name in {"evaluation", "hosts"} or path.name.endswith(".local.yaml"):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        # The registered non-composable SGLang example does not load at all.
        if raw.get("service_profile") in {None, "correction"} and "sglang-qwen-image" not in (
            path.name
        ):
            profiles.append(path.relative_to(ROOT).as_posix())
    return profiles


@pytest.mark.parametrize("profile", _round_trip_profiles())
def test_profile_payload_round_trips_through_the_loader(tmp_path: Path, profile: str) -> None:
    # Sol S3: a dumped disabled profile omitted the required key and could not reload.
    from image_correction.r1_cli_manifests import runtime_settings_sha256

    original = load_runtime_settings(profile, ROOT)
    payload = runtime_settings_profile_payload(original.settings)
    assert "placement_planning" in payload
    relative = _write_profile(tmp_path, "configs/round-trip.yaml", payload)
    reloaded = load_runtime_settings(relative, tmp_path)
    assert reloaded.settings == original.settings
    # The settings hash, and so every evidence binding, is unchanged by the round trip.
    assert runtime_settings_sha256(reloaded) == runtime_settings_sha256(original)


def test_round_trip_covers_a_disabled_profile_and_dev() -> None:
    profiles = _round_trip_profiles()
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} <= set(profiles)
    disabled = load_runtime_settings("configs/linux-h200.yaml", ROOT).settings
    assert disabled.placement_planning is None
    # The hash dump still omits the null block; only the profile serializer keeps it.
    assert "placement_planning" not in disabled.model_dump(mode="json")
    assert runtime_settings_profile_payload(disabled)["placement_planning"] is None
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert (
        runtime_settings_profile_payload(dev)["placement_planning"]
        == (dev.model_dump(mode="json")["placement_planning"])
    )


def test_missing_placement_key_error_names_the_key_and_how_to_disable_it(
    tmp_path: Path,
) -> None:
    payload = _raw("configs/linux-h200.yaml")
    del payload["placement_planning"]
    relative = _write_profile(tmp_path, "configs/no-placement.yaml", payload)
    with pytest.raises(ConfigurationError, match="placement_planning") as caught:
        load_runtime_settings(relative, tmp_path)
    assert "null" in str(caught.value)


def test_host_contact_below_the_safety_floor_fails_configuration() -> None:
    field = PlacementPlanningSettings.model_fields["min_host_contact_fraction"]
    lower = next(item.ge for item in field.metadata if hasattr(item, "ge"))
    assert lower == MIN_HOST_SUPPORT_FRACTION
    payload = _example_payload()
    payload["placement_planning"]["min_host_contact_fraction"] = 0.05
    with pytest.raises(ValueError, match=r"greater than or equal to 0\.1"):
        RuntimeSettings.model_validate(payload)
    payload["placement_planning"]["min_host_contact_fraction"] = 0.1
    settings = RuntimeSettings.model_validate(payload)
    assert placement_host_contact_fraction(settings) == 0.1


def test_host_contact_reaches_support_assembly_only_when_placement_is_enabled() -> None:
    payload = _example_payload()
    payload["placement_planning"]["min_host_contact_fraction"] = 0.45
    assert placement_host_contact_fraction(RuntimeSettings.model_validate(payload)) == 0.45
    payload["placement_planning"]["enabled"] = False
    assert placement_host_contact_fraction(RuntimeSettings.model_validate(payload)) is None
    payload["placement_planning"] = None
    assert placement_host_contact_fraction(RuntimeSettings.model_validate(payload)) is None


def test_configuration_bounds_match_the_protocol_limits() -> None:
    fields = PlacementPlanningSettings.model_fields

    def upper(name: str) -> int:
        return cast(int, next(item.le for item in fields[name].metadata if hasattr(item, "le")))

    assert upper("max_placements_per_audit") == MAX_PLACEMENT_GROUPS
    assert upper("max_added_instances") == MAX_ADDED_INSTANCES


def test_standalone_correction_profile_may_declare_placement_but_others_may_not() -> None:
    correction = _example_payload(CORRECTION_PROFILE)
    block = copy.deepcopy(correction["placement_planning"])
    assert RuntimeSettings.model_validate(correction).placement_planning is not None
    for profile in ("configs/services/vlm.example.yaml", "configs/services/sam3.example.yaml"):
        other = _example_payload(profile)
        assert RuntimeSettings.model_validate(other).placement_planning is None
        other["placement_planning"] = copy.deepcopy(block)
        with pytest.raises(ValueError, match="unrelated sections"):
            RuntimeSettings.model_validate(other)


def test_runtime_passes_the_configured_limits_to_the_auditor(project_tmp: Path) -> None:
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from tests.unit.test_requirement_runtime import (
        _resolved,
        _unused_async_qwen_context,
        _unused_qwen_context,
    )

    resolved = _resolved(project_tmp)
    configured = resolved.settings.placement_planning
    assert configured is not None and configured.enabled
    changed = configured.model_copy(update={"max_occlusion_fraction": 0.05})
    resolved = replace(
        resolved, settings=resolved.settings.model_copy(update={"placement_planning": changed})
    )
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )
    try:
        assert runtime.auditor._placement == placement_limits_from_settings(changed)
        assert runtime.auditor._placement is not None
        assert runtime.auditor._placement.max_occlusion_fraction == 0.05
    finally:
        runtime.close()


def test_placement_group_is_an_immutable_value() -> None:
    group = PlacementGroup(0, "cat", (2,), (0,), (3,))
    assert group.required_total == 1 and group.relation is None
    with pytest.raises(AttributeError):
        group.target = "dog"  # type: ignore[misc]


PAIR_PROMPT = "Exactly two cups, the cups are ceramic"
PAIR_ITEMS = [("count", "Exactly two cups"), ("attribute", "the cups are ceramic")]
PAIR_BOXES = [
    [[100, 100, 200, 200], [400, 100, 500, 200]],
    [[100, 350, 200, 450], [400, 350, 500, 450]],
]


def _pair_case(
    first: str, second: str
) -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal], Any]:
    """Two add proposals for the one object the COUNT and ATTRIBUTE requirements name."""
    ledger = make_ledger(PAIR_PROMPT, PAIR_ITEMS, max_excerpt_units=24)
    answers = verdicts(MISSING, MISSING)
    proposals = {0: add(first, "Add two ceramic cups."), 1: add(second, "Add the missing cups.")}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    return ledger, answers, proposals, plan


def _pair_reply(ledger: RequirementLedger, group: PlacementGroup, boxes: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "object": group.target,
        "required_total": group.required_total,
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "new_boxes": boxes,
        "status": "proposed",
    }
    if group.keep_indices:
        raw["keep"] = {
            f"k{position}": {"item": ledger.requirements[index].text, "boxes": []}
            for position, index in enumerate(group.keep_indices)
        }
    return raw


@pytest.mark.parametrize(
    "second",
    ["cup", "Cup", "the cup", "\uff43\uff55\uff50", "\uff23\uff35\uff30", "\uff43up", "a Cup"],
)
def test_a8_one_object_named_in_two_spellings_is_placed_once(second: str) -> None:
    """A7-F1 (Opus and Sol): width, case and determiner are normalization, one group."""
    ledger, answers, proposals, plan = _pair_case("cup", second)
    assert not plan.failures
    (group,) = plan.groups
    assert group.indices == (0, 1) and group.required_total == 2 and group.target == "cup"
    assert group.keep_indices == ()
    reply = parse_placement_reply(ledger, group, LIMITS, _pair_reply(ledger, group, PAIR_BOXES[0]))
    outcome = finalize_placements(plan, (validate_placement(ledger, group, reply, LIMITS),), LIMITS)
    assert outcome.review_reason_codes() == ()
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        PAIR_PROMPT,
    )
    (edit,) = audit.edits
    assert edit.operation is EditOperationKind.ADD
    assert set(edit.requirement_ids) == {item.id for item in ledger.requirements}
    assert edit.change_instruction == "Add two ceramic cups. Add the missing cups."
    assert sum(region.kind is RegionKind.PLACEMENT for region in audit.regions) == 2
    assert reconcile_audit_plan(ledger, audit).edit_authorized


@pytest.mark.parametrize("second", ["cups", "the cups", "CUPS", "\uff43\uff55\uff50\uff53"])
def test_a8_one_object_named_in_two_numbers_is_refused_before_any_call(second: str) -> None:
    """A7-F1: "cup" and "cups" bind the same count; the pair is refused, never doubled."""
    ledger, answers, proposals, plan = _pair_case("cup", second)
    assert not plan.groups
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)
    # Hostile caller-supplied per-proposal groups: each alone validates, since each binds
    # the trusted total 2, so only the pair check can stop four cups downstream.
    groups = [
        PlacementGroup(
            slot=slot,
            target=target,
            indices=(slot,),
            keep_indices=(1 - slot,),
            forbidden_indices=(),
            required_total=2,
        )
        for slot, target in enumerate(("cup", second))
    ]
    decisions = []
    for group, boxes in zip(groups, PAIR_BOXES, strict=True):
        reply = parse_placement_reply(ledger, group, LIMITS, _pair_reply(ledger, group, boxes))
        decision = validate_placement(ledger, group, reply, LIMITS)
        assert decision.code is None and len(decision.new_boxes) == 2
        decisions.append(decision)
    outcome = finalize_placements(plan, tuple(decisions), LIMITS)
    assert [item.code for item in outcome.decisions] == [PlacementCode.TARGET_AMBIGUOUS] * 2
    assert outcome.review_reason_codes() == ("placement_target_ambiguous",)
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        PAIR_PROMPT,
    )
    assert audit.recommendation is Recommendation.REVIEW and not audit.edits
    assert not reconcile_audit_plan(ledger, audit).edit_authorized


def test_a8_one_object_named_in_two_numbers_without_a_count_is_refused() -> None:
    """With no count, "cup" and "cups" would each add one cup: two for "a cup"."""
    ledger = make_ledger(
        "a cup, the cups are ceramic",
        [("entity", "a cup"), ("attribute", "the cups are ceramic")],
        max_excerpt_units=24,
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, MISSING),
        proposals={0: add("cup"), 1: add("cups")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)


def test_a8_two_targets_that_consume_one_count_are_refused() -> None:
    """Number tolerance links "boxe" to "boxes" but not to "box"; the shared count decides."""
    ledger = make_ledger(
        "two boxes, the boxes are red",
        [("count", "two boxes"), ("attribute", "the boxes are red")],
        max_excerpt_units=24,
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, MISSING),
        proposals={0: add("box"), 1: add("boxe")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)


def test_a8_distinct_objects_keep_their_own_groups() -> None:
    ledger = make_ledger("two cups, a plate", [("count", "two cups"), ("entity", "a plate")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, MISSING),
        proposals={0: add("cup"), 1: add("the plates")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.failures
    assert [(group.target, group.indices, group.required_total) for group in plan.groups] == [
        ("cup", (0,), 2),
        ("the plates", (1,), 1),
    ]


@pytest.mark.parametrize(
    "word",
    [
        "beneath",
        "atop",
        "like",
        "unlike",
        "till",
        "next",
        "last",
        "excluding",
        "regarding",
        "versus",
        "nary",
        "naught",
        "nil",
        "theyre",
        "thats",
        "theres",
        "shouldve",
        "whoever",
        "anywhere",
        "same",
        "own",
        "lest",
        "albeit",
        "sans",
        "very",
        "also",
        "given",
    ],
)
@pytest.mark.parametrize("slot", ["proposal", "location"])
def test_a8_completed_function_classes_reconcile(word: str, slot: str) -> None:
    """Opus N-B: closed-class words the A7 vocabulary missed certify no noun slot."""
    if slot == "proposal":
        _assert_a7_reconciliation(f"two cups {word}", target=f"cup {word}")
    else:
        entity = f"the table {word}"
        _assert_a7_reconciliation(f"two cups on {entity}", entity=entity)


def _refused_end_to_end(
    ledger: RequirementLedger,
    answers: tuple[ObservationVerdict, ...],
    proposals: dict[int, EditProposal],
    plan: PlacementPlan,
    prompt: str,
    limits: PlacementLimits = LIMITS,
) -> AuditPlan:
    """A plan refused before any call reaches review and authorizes no edit."""
    assert not plan.groups
    outcome = finalize_placements(plan, (), limits)
    assert outcome.review_reason_codes() == tuple(
        dict.fromkeys(plan.failures[index].value for index in sorted(plan.failures))
    )
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    assert audit.recommendation is Recommendation.REVIEW and not audit.edits
    assert not reconcile_audit_plan(ledger, audit).edit_authorized
    return audit


def _authorized_end_to_end(
    ledger: RequirementLedger,
    answers: tuple[ObservationVerdict, ...],
    proposals: dict[int, EditProposal],
    plan: PlacementPlan,
    prompt: str,
    boxes: Any,
    limits: PlacementLimits = LIMITS,
) -> AuditPlan:
    """The one group places ``boxes`` and the plan authorizes one ADD edit."""
    assert not plan.failures
    (group,) = plan.groups
    assert group.required_total == len(boxes)
    reply = parse_placement_reply(ledger, group, limits, _pair_reply(ledger, group, boxes))
    outcome = finalize_placements(plan, (validate_placement(ledger, group, reply, limits),), limits)
    assert outcome.review_reason_codes() == ()
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    (edit,) = audit.edits
    assert edit.operation is EditOperationKind.ADD
    assert set(edit.requirement_ids) == {ledger.requirements[i].id for i in group.indices}
    assert sum(region.kind is RegionKind.PLACEMENT for region in audit.regions) == len(boxes)
    assert reconcile_audit_plan(ledger, audit).edit_authorized
    return audit


def _plan(
    items: list[tuple[str, str]],
    proposals: dict[int, EditProposal],
    limits: PlacementLimits = LIMITS,
) -> tuple[str, RequirementLedger, tuple[ObservationVerdict, ...], PlacementPlan]:
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=24)
    answers = verdicts(*(MISSING for _ in items))
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=limits
    )
    return prompt, ledger, answers, plan


@pytest.mark.parametrize(
    "second,attribute",
    [
        ("cup", "the mug is red"),
        ("the cup", "the mug is red"),
        ("\uff43\uff55\uff50", "the mug is red"),
        ("a Cup", "the mug is red"),
        pytest.param("cup", "it is red", id="pronoun-only"),
    ],
)
def test_a9_merged_proposal_cannot_ride_on_its_sibling_requirement(
    second: str, attribute: str
) -> None:
    """A8-F1 (Opus): every grouped requirement must name the target itself.

    "the mug is red" never names a cup, so adding a cup cannot resolve it; the group is
    refused and the mug keeps its review. A requirement that names the object only by
    a pronoun ("it is red") is the recorded cost of the same rule.
    """
    items = [("entity", "a cup"), ("attribute", attribute)]
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=24)
    answers = verdicts(MISSING, WRONG)
    proposals = {0: add("cup"), 1: add(second)}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_UNBOUND)
    _refused_end_to_end(ledger, answers, proposals, plan, prompt)


def test_a9_merged_proposals_bind_when_each_requirement_names_the_target() -> None:
    """Control for A8-F1: the merge keeps working when both requirements name the cup."""
    items = [("entity", "a cup"), ("attribute", "the cup is red")]
    proposals = {0: add("cup"), 1: add("the cup")}
    prompt, ledger, answers, plan = _plan(items, proposals)
    (group,) = plan.groups
    assert group.indices == (0, 1) and group.target == "cup"
    _authorized_end_to_end(ledger, answers, proposals, plan, prompt, PAIR_BOXES[0][:1])


@pytest.mark.parametrize(
    "items,targets",
    [
        pytest.param(
            [
                ("count", "his two cups"),
                ("count", "her two cups"),
                ("identity", "her cups are separate objects from his cups"),
            ],
            ("his cup", "her cup", "her cup"),
            id="possessive-count",
        ),
        pytest.param(
            [
                ("entity", "this cup"),
                ("entity", "that cup"),
                ("identity", "that cup is distinct from this cup"),
            ],
            ("this cup", "that cup", "that cup"),
            id="demonstrative-entity",
        ),
        pytest.param(
            [("count", "Exactly two cups"), ("entity", "their cup")],
            ("cup", "their cup"),
            id="mixed-bare-and-possessive",
        ),
        pytest.param(
            [("entity", "a cup"), ("entity", "these cups")],
            ("the cup", "these cups"),
            id="mixed-article-and-demonstrative",
        ),
        pytest.param(
            [("entity", "its cup"), ("entity", "this cup")],
            ("its cup", "this cup"),
            id="possessive-and-demonstrative",
        ),
    ],
)
def test_a9_identity_bearing_determiners_are_refused_not_merged(
    items: list[tuple[str, str]], targets: tuple[str, ...]
) -> None:
    """A8 SOL61-F1: possessive and demonstrative determiners stay part of the identity.

    Groups whose head nominal matches but whose identity-bearing determiners differ, or
    where only one carries such a determiner, are refused, so no total is halved and no
    two identities are collapsed into one addition.
    """
    proposals = {index: add(target) for index, target in enumerate(targets)}
    limits = replace(LIMITS, max_placements_per_audit=8, max_added_instances=8)
    prompt, ledger, answers, plan = _plan(items, proposals, limits)
    assert dict(plan.failures) == dict.fromkeys(proposals, PlacementCode.TARGET_AMBIGUOUS)
    _refused_end_to_end(ledger, answers, proposals, plan, prompt, limits)


@pytest.mark.parametrize("second", ["his cup", "His Cup", "\uff48\uff49\uff53 cup", "his cups"])
def test_a9_one_identity_bearing_determiner_merges_or_refuses_like_a_bare_target(
    second: str,
) -> None:
    """The same possessive identity merges (case, width); its number variant refuses."""
    ledger, answers, proposals, plan = _pair_case("his cup", second)
    if second == "his cups":
        assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)
        _refused_end_to_end(ledger, answers, proposals, plan, PAIR_PROMPT)
        return
    (group,) = plan.groups
    assert group.indices == (0, 1) and group.target == "his cup"
    _authorized_end_to_end(ledger, answers, proposals, plan, PAIR_PROMPT, PAIR_BOXES[0])


IRREGULAR_PAIRS = [
    ("children", "child"),
    ("people", "person"),
    ("mice", "mouse"),
    ("geese", "goose"),
    ("teeth", "tooth"),
    ("women", "woman"),
    ("puppies", "puppy"),
    ("knives", "knife"),
    ("wolves", "wolf"),
    ("shelves", "shelf"),
]


@pytest.mark.parametrize("plural,singular", IRREGULAR_PAIRS)
def test_a9_irregular_plural_counts_bind_the_singular_target(plural: str, singular: str) -> None:
    """A8-F2 (Opus): the closed list and the -ies/-ves/-men rules reach ``trusted_count``."""
    assert trusted_count(f"Exactly two {plural}", singular) == 2
    assert trusted_count(f"Exactly two {plural}", plural) == 2
    assert trusted_count(f"Exactly two {plural}", "cup") is None
    assert trusted_count("Exactly two caves", "cafe") is None


@pytest.mark.parametrize("counted", [True, False], ids=["count", "no-count"])
@pytest.mark.parametrize("plural,singular", IRREGULAR_PAIRS)
def test_a9_one_object_named_in_two_irregular_numbers_is_refused(
    plural: str, singular: str, counted: bool
) -> None:
    """A8-F2 (Opus) and the SOL61 residual: child/children refuse exactly as cup/cups.

    With a count, the plural group would take the total and the singular group would add
    one more; without one, each would add one. Both pairs are refused before any call.
    """
    if counted:
        items = [("count", f"Exactly two {plural}"), ("attribute", f"the {singular} is red")]
        proposals = {0: add(plural), 1: add(singular)}
    else:
        items = [("entity", f"a {singular}"), ("attribute", f"the {plural} are red")]
        proposals = {0: add(singular), 1: add(plural)}
    prompt, ledger, answers, plan = _plan(items, proposals)
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)
    _refused_end_to_end(ledger, answers, proposals, plan, prompt)


@pytest.mark.parametrize(
    "extra", [None, "the child is smiling"], ids=["plain", "singular-attribute"]
)
def test_a9_c05_singular_attribute_cannot_add_a_fourth_child(extra: str | None) -> None:
    """A8-F2 (Opus) C05 variant: real requirement texts plus one singular attribute.

    Plain C05 still authorizes exactly three children; with "the child is smiling" the
    singular group shares the count and the head noun, so the plan is refused instead of
    adding a fourth child.
    """
    fixture = yaml.safe_load((ROOT / "configs/evaluation/sprint4-cases.yaml").read_text())
    case = next(item for item in fixture["cases"] if item["case_id"] == "C05")
    items = [(item["kind"], item["text"]) for item in case["requirements"]]
    proposals = {0: add("children"), 1: add("children")}
    if extra is not None:
        items.append(("attribute", extra))
        proposals[len(items) - 1] = add("child")
    prompt = " ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=16)
    answers = verdicts(*(MISSING if index in proposals else SAT for index in range(len(items))))
    limits = replace(LIMITS, max_added_instances=3)
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=limits
    )
    if extra is not None:
        assert dict(plan.failures) == dict.fromkeys(proposals, PlacementCode.TARGET_AMBIGUOUS)
        _refused_end_to_end(ledger, answers, proposals, plan, prompt, limits)
        return
    boxes = [[100, 100, 200, 200], [400, 100, 500, 200], [700, 100, 800, 200]]
    (group,) = plan.groups
    assert group.indices == (0, 1) and group.keep_indices == ()
    _authorized_end_to_end(ledger, answers, proposals, plan, prompt, boxes, limits)
