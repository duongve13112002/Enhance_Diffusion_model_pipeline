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
import re
from dataclasses import fields as dataclass_fields
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from hypothesis import assume, event, example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.support_assembly as assembly_module
from image_correction import observation_audit as observation_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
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
from image_correction.config import (
    ConfigurationError,
    PlacementPlanningSettings,
    RuntimeSettings,
    SupportPreviewSettings,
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
    COUNT_GRAMMAR_MAX,
    MAX_ADDED_INSTANCES,
    MAX_EXISTING_INSTANCES,
    MAX_PLACEMENT_GROUPS,
    MAX_SCENE_OBJECTS,
    MIN_HOST_SUPPORT_FRACTION,
    PLACEMENT_COORDINATE_SCALE,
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
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedPlacement,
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
from image_correction.support_preview import (
    FrozenSupportPreview,
    PluralCandidateApproval,
    create_support_preview,
)
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_non_runtime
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
COUNT_PROMPT = "a intact table, two cups on the table"

LIMITS = PlacementLimits(
    max_placements_per_audit=2,
    min_box_area_fraction=0.002,
    max_box_area_fraction=0.25,
    max_occlusion_fraction=0.3,
    min_host_contact_fraction=0.2,
    host_match_min_iou=0.9,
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


# test-only: every max_excerpt_units value passed below (4, 8, 16, 24, 64) is a fixture choice that
# lets one synthetic excerpt count as atomic; the production limit is the configured
# requirement_planner.max_atomic_excerpt_units, which the contract caps at 64.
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
        edit_instruction=False,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=max_excerpt_units,
        order_verdicts=None,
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


def count_ledger(prompt: str = COUNT_PROMPT, count: str = "two cups") -> RequirementLedger:
    return make_ledger(
        prompt,
        [("entity", "a intact table"), ("count", count), ("relation", "cups on the table")],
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
        "keep": {"k0": {"item": "a intact table", "boxes": [TABLE]}},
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
        ("there are two coherent cups on the table", "cup", None),
        ("two coffee cups", "coffee cup", 2),
        ("a pair of cups", "cup", None),
        ("two pairs of cups", "cup", None),
        ("two sets of cups", "cup", None),
        ("a dozen cups", "cup", None),
        # R-195: one contiguous numeral is one number, never its first word.
        ("twenty two cups", "cup", 22),
        ("twenty-two cups", "cup", 22),
        ("forty two cups", "cup", 42),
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
        ("2\u00b2 cats", "cat", None),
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
        ("one cup is coherent", "cup", None),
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
        ("two cups, one cup is coherent", "cup", None),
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
        ("a cat on top of the intact bench", ("on", "intact bench")),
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
    five = count_ledger("a intact table, five cups on the table", "five cups")
    over = count_reply(required_total=5, new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]])
    assert codes_for(*count_case(five), over) == (PlacementCode.COUNT_INCONSISTENT.value,)


def test_a_count_has_no_configured_added_instance_limit() -> None:
    # R-195: three cups are planned under the same limits as two; only the transport bound
    # of the reply (MAX_ADDED_INSTANCES) can stop a request, under its own named code.
    three = count_ledger("a intact table, three cups on the table", "three cups")
    ledger, verdict_tuple, proposals = count_case(three)
    reply = count_reply(required_total=3, new_boxes=[[500, 480, 600, 580], [700, 480, 800, 580]])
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
    three = count_ledger("a intact table, three cups on the table", "three cups")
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
        "a intact table, a lamp, two cups on the table",
        [
            ("entity", "a intact table"),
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
        "a intact table, a cup next to the table",
        [("entity", "a intact table"), ("relation", "a cup next to the table")],
    )
    reply = count_reply(
        required_total=1,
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
    """I1: with at most one group per plan, two hand-built decisions are both refused.

    The Attempt 2 cross-group geometry (occlusion and protected boxes between groups)
    is gone because no plan can hold a second group; this row proves a caller cannot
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
    single = finalize_placements(plan, (PlacementDecision(group, None, None, (box,)),), LIMITS)
    assert [item.code for item in single.decisions] == [None]
    for first_box, second_box in ((box, box), (box, apart), (apart, box)):
        outcome = finalize_placements(
            plan,
            (
                PlacementDecision(group, None, None, (first_box,)),
                PlacementDecision(other, None, None, (second_box,)),
            ),
            LIMITS,
        )
        assert [item.code for item in outcome.decisions] == [PlacementCode.TARGET_AMBIGUOUS] * 2
        assert not outcome.accepted()
    # A decision that already failed keeps its own code beside the refused one.
    failed = PlacementDecision(other, PlacementCode.UNRESOLVED)
    outcome = finalize_placements(
        plan, (PlacementDecision(group, None, None, (box,)), failed), LIMITS
    )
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
    one_group = replace(LIMITS, max_placements_per_audit=1)
    assert codes(
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT), proposals=two, limits=one_group
    ) == {
        0: PlacementCode.LIMIT_EXCEEDED,
        2: PlacementCode.LIMIT_EXCEEDED,
    }
    # The model named an object the requirement does not: no call.
    assert codes(proposals={2: add("dog")}) == {2: PlacementCode.TARGET_UNBOUND}
    # I1: two objects never place, whether or not either noun is bound to its text.
    assert codes(
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT),
        proposals={0: add("bench"), 2: add("tiger")},
    ) == {0: PlacementCode.TARGET_AMBIGUOUS, 2: PlacementCode.TARGET_AMBIGUOUS}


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
        "a bench, a cat, no lakeside cat",
        [("entity", "a bench"), ("entity", "a cat"), ("negative", "no lakeside cat")],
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
            [("entity", "a intact table"), ("count", "a pair of cups")],
            PlacementCode.COUNT_UNESTABLISHED,
        ),
        (
            [("entity", "a intact table"), ("relation", "a cup behind the table")],
            PlacementCode.RELATION_UNSUPPORTED,
        ),
        (
            [("entity", "a intact table"), ("relation", "a cup on the table near the lamp")],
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


@pytest.mark.parametrize("count", ["two pairs of cups", "twenty two cups and one plate"])
def test_a_compound_quantity_never_becomes_the_trusted_total(count: str) -> None:
    # Sol S1: "twenty two cups" once bound a total of 2 (it now reads 22 as one numeral); a
    # second number anywhere still leaves the total unestablished.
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
    # I3: a count that shares no word with the target counts something spelling cannot
    # relate to it ("dogs" may be the animals the cat is one of), so the plan reviews.
    ledger = make_ledger("a cat, two dogs", [("entity", "a cat"), ("count", "two dogs")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT),
        proposals={0: add("cat")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


@pytest.mark.parametrize(
    "kind", ["entity", "attribute", "identity", "count", "relation", "event", "global"]
)
@pytest.mark.parametrize(
    "count,target,expected",
    [
        ("two coherent cups", "cup", None),
        ("two coherent cups", "coherent cup", 2),
        ("two cups", "cup", 2),
        ("TWO cups", "cup", 2),
        # I2: a no-break space or a full-width spelling is outside the closed alphabet.
        ("two\u00a0cups", "cup", None),
        ("\uff34\uff37\uff2f \uff23\uff35\uff30\uff33", "cup", None),
        ("two cup handles", "cup", None),
        # I3: a quantity of an unrelated noun is unbound, so the plan reviews.
        ("two dogs", "cup", None),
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
    text = "two coherent cups"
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
        # H1: "and" is outside the closed sentence grammar, so a second noun phrase reviews.
        ("a cup and a saucer", "entity", None),
        ("tw\u200do cups", "entity", None),
        ("two\u200b cups", "entity", None),
        # I2: full-width letters are outside the closed alphabet, so they review.
        ("\uff34\uff37\uff2f cups", "entity", None),
        ("\uff34\uff37\uff2f \uff23\uff35\uff30\uff33", "entity", None),
        ("tw\u043e cups", "entity", None),
        ("tw\u200do cups", "count", None),
        ("two\u200b cups", "count", None),
        ("\uff34\uff37\uff2f cups", "count", None),
        ("\uff34\uff37\uff2f \uff23\uff35\uff30\uff33", "count", None),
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
            [("entity", "a cup"), ("attribute", "one cup is coherent"), ("count", "two cups")],
            "cup",
            {0},
            None,
        ),
        # I3: a hyphenated "two-story" is not the closed measure phrase, so it reviews.
        (
            [
                ("entity", "a two-story house"),
                ("entity", "a balcony"),
                ("relation", "a balcony on the house"),
            ],
            "balcony",
            {1, 2},
            None,
        ),
        # The real C02 count ("two stories tall") measures a size and counts no object.
        (
            [
                ("count", "The lakeside house remains two stories tall."),
                ("entity", "The house has a coherent balcony."),
            ],
            "balcony",
            {1},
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
        limits=LIMITS,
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
        # C2R Attempt 5: a bare "a balcony" beside "a balcony on the house" is two frames
        # and refuses (``test_c2r5_*``); two spellings of one relation still merge.
        items = [
            ("entity", "a lakeside house"),
            ("relation", "a balcony on the house"),
            ("relation", "the balcony is on top of the house"),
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
    ledger = make_ledger(prompt, items, max_excerpt_units=16)
    answers = verdicts(SAT, MISSING, MISSING)
    proposals = {1: add(target), 2: add(target)}
    limits = LIMITS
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
        ("two cups on the intact table.", "cup", ("intact table",), 2),
        ("two coherent cups on the table", "coherent cup", ("table",), 2),
        ("two coherent cups on the table", "cup", ("table",), None),
        ("two cups on the table", "cup", (), None),
        ("two cups on the table", "cup", ("table lamp",), None),
        ("two cups on the table", "cup", ("intact table",), None),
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
    fixture = yaml.safe_load(
        (ROOT / "configs/evaluation/sprint4-cases.yaml").read_text(encoding="utf-8")
    )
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
    outcome = decide(ledger, answers, proposals, raw, LIMITS)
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
        # I2: a compatibility numeral is a non-ASCII N code point; it reviews at plan level
        # even though trusted_count alone still reads it (see the count tests).
        pytest.param("\u2461", 2, PlacementCode.COUNT_UNESTABLISHED, id="circled-digit"),
        pytest.param("\u00b2", 2, PlacementCode.COUNT_UNESTABLISHED, id="superscript-digit"),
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
    "extra,expected", [("", None), ("intact ", PlacementCode.COUNT_UNESTABLISHED)]
)
def test_a7_nominal_length_boundary_reconciles(
    slot: str, extra: str, expected: PlacementCode | None
) -> None:
    modifiers = f"{extra}coherent coherent coherent lakeside"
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
    "text,target,negative,expected",
    [
        ("2 cups", "cup", "no cups", PlacementCode.CONFLICTS_WITH_NEGATION),
        ("2 cups", "cup", "no c\uff55p\uff53", PlacementCode.CONFLICTS_WITH_NEGATION),
        ("2 cups", "\uff43up", "no \uff43u\uff50s", PlacementCode.CONFLICTS_WITH_NEGATION),
        # I2 refuses a non-ASCII group text before the negation is compared.
        ("\uff12 cups", "cup", "no cups", PlacementCode.COUNT_UNESTABLISHED),
        ("\uff12 cups", "cup", "no \uff43\uff55\uff50\uff53", PlacementCode.COUNT_UNESTABLISHED),
        (
            "\uff12 \uff23\uff35\uff30\uff33",
            "\uff23\uff35\uff30",
            "NO CUPS",
            PlacementCode.COUNT_UNESTABLISHED,
        ),
    ],
)
def test_a7_negative_normalization_reconciles(
    text: str, target: str, negative: str, expected: PlacementCode
) -> None:
    _assert_a7_reconciliation(text, target=target, negative=negative, expected=expected)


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
        "a intact table, two cups on the table",
        [("entity", "a intact table"), ("entity", "two cups"), ("relation", "cups on the table")],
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
        ([("attribute", "~2 coherent cups"), ("entity", "a saucer")], {0}),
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
            "scope": "add_missing_object",
            "target": target,
            "operation": "none",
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


def test_two_objects_spend_no_placement_call_and_review(project_tmp: Path) -> None:
    """I1 at the service level: a bench and a cat never place, so no call is spent.

    Attempt 2 shared the repair budget across two objects; a plan now holds at most one
    group, so the shared budget is exercised by the single-object repair rows above.
    """
    audit_calls, _ = _bench_and_cat_calls()
    transport = ScriptedTransport(audit_calls)
    execution: AuditExecution = _service(project_tmp, transport, LIMITS).audit(
        _invocation(project_tmp, approved(max_extra_vlm_calls=1))
    )

    assert len(transport.calls) == 2
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.TARGET_AMBIGUOUS.value,)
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
    # C2R Attempt 5: a bare "a cup" beside "a cup on the table" is two
    # frames and refuses, so the hosted plan rests on the relation requirement alone.
    ledger = make_ledger(
        CUP_PROMPT,
        [("entity", "a intact table"), ("relation", "a cup on the table")],
        max_excerpt_units=8,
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


EXAMPLE_PROFILE = "configs/external-qwen.example.yaml"
CORRECTION_PROFILE = "configs/services/correction.example.yaml"


def _example_payload(path: str = EXAMPLE_PROFILE) -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def _raw(relative: str) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load((ROOT / relative).read_text(encoding="utf-8")))


def test_profiles_declare_placement_and_dev_enables_it_conservatively() -> None:
    # Schema/profile validation is independent of machine-specific interpreter paths.
    # Managed-runtime environment resolution remains a canonical-checkout check.
    profiles = ("configs/dev.yaml", EXAMPLE_PROFILE, CORRECTION_PROFILE, "configs/linux-h200.yaml")
    loaded = {}
    for path in profiles:
        raw = _raw(path)
        assert raw["policy"]["placement_approval"] == "review_required"
        settings = RuntimeSettings.model_validate(raw)
        loaded[path] = settings
        assert settings.placement_planning is not None and settings.placement_planning.enabled
        # Placement edits still need trusted approval; the examples keep review.
        assert settings.policy.placement_approval == "review_required"
        serialized = runtime_settings_profile_payload(settings)
        assert serialized["placement_planning"] == raw["placement_planning"]
        assert (
            RuntimeSettings.model_validate(serialized).placement_planning
            == settings.placement_planning
        )
    dev = loaded["configs/dev.yaml"]
    assert dev.placement_planning is not None
    assert dev.placement_planning.model_dump() == {
        "enabled": True,
        "max_placements_per_audit": 1,
        "min_box_area_fraction": 0.002,
        "max_box_area_fraction": 0.25,
        "max_occlusion_fraction": 0.2,
        "min_host_contact_fraction": 0.2,
        "host_match_min_iou": 0.9,
        "max_adjacency_gap_fraction": 0.05,
        "max_instance_scale_ratio": 3.0,
        "max_schema_repairs": 1,
        "request_timeout_seconds": 90.0,
    }
    # approved_scope is enabled only after the PM's live grounding check (decision 124b).
    assert dev.policy.placement_approval == "review_required"
    production = loaded["configs/linux-h200.yaml"]
    assert production.placement_planning == loaded[CORRECTION_PROFILE].placement_planning
    assert production.placement_planning is not None
    assert production.placement_planning.request_timeout_seconds == 60.0
    assert production.correction is not None and production.vision is not None
    assert 2 * production.placement_planning.request_timeout_seconds <= (
        production.correction.service.planning_timeout_seconds
    )
    assert production.placement_planning.request_timeout_seconds <= (
        production.vision.request_timeout_seconds
    )
    too_slow = _raw("configs/linux-h200.yaml")
    too_slow["placement_planning"]["request_timeout_seconds"] = 121.0
    with pytest.raises(ValueError, match="vision request timeout"):
        RuntimeSettings.model_validate(too_slow)
    for field, value in (
        ("enabled", False),
        ("min_box_area_fraction", 0.01),
        ("max_box_area_fraction", 0.4),
        ("max_occlusion_fraction", 0.1),
        ("min_host_contact_fraction", 0.5),
        ("max_adjacency_gap_fraction", 0.1),
        ("max_instance_scale_ratio", 2.0),
        ("max_schema_repairs", 0),
        ("request_timeout_seconds", 45.0),
    ):
        override = _raw("configs/linux-h200.yaml")
        assert override["placement_planning"][field] != value
        # These overrides are independent of automatic ADD, whose cross-checks have
        # their own tests (test_automatic_add_config).
        override["correction"]["review"].pop("automatic_add")
        override["placement_planning"][field] = value
        settings = RuntimeSettings.model_validate(override)
        assert settings.placement_planning is not None
        assert getattr(settings.placement_planning, field) == value
        limits = placement_limits_from_settings(settings.placement_planning)
        if field == "enabled":
            assert limits is None
        else:
            assert limits is not None and getattr(limits, field) == value
    multiple_groups = _raw("configs/linux-h200.yaml")
    # Decision 282b: even with automatic count reading the setting stays one kind; the
    # reading planner has no kind count (test_fix282_multi_kind).
    multiple_groups["placement_planning"]["max_placements_per_audit"] = 2
    with pytest.raises(ValueError, match="is not implemented"):
        RuntimeSettings.model_validate(multiple_groups)


def test_the_placement_worst_case_must_stay_strictly_below_the_planning_stage() -> None:
    # R3-CI-FIX11: the runtime admits a placement call only while ``elapsed + worst case`` stays
    # within the stage budget (audit_service ``_place_missing_objects``), so a worst case equal
    # to the stage deadline can never be admitted after any time has passed. Validation refuses
    # that edge instead of accepting a profile whose placement calls always end as
    # ``placement_deadline_exceeded``.
    # The dev profile is used: linux-h200 reaches the planner-deadline floor of the planning
    # stage before this edge.
    raw = _raw("configs/dev.yaml")
    placement = raw["placement_planning"]
    worst_case = (
        placement["max_placements_per_audit"]
        * (1 + placement["max_schema_repairs"])
        * placement["request_timeout_seconds"]
    )
    assert raw["correction"]["service"]["planning_timeout_seconds"] > worst_case  # the profile
    raw["correction"]["service"]["planning_timeout_seconds"] = worst_case + 1.0
    below = RuntimeSettings.model_validate(raw)  # one step below the edge: accepted
    assert below.correction is not None
    assert below.correction.service.planning_timeout_seconds == worst_case + 1.0

    raw["correction"]["service"]["planning_timeout_seconds"] = worst_case
    with pytest.raises(ValueError, match="must stay below the correction planning stage deadline"):
        RuntimeSettings.model_validate(raw)  # exactly at the edge: refused

    raw["correction"]["service"]["planning_timeout_seconds"] = worst_case - 1.0
    with pytest.raises(ValueError, match="must stay below the correction planning stage deadline"):
        RuntimeSettings.model_validate(raw)  # beyond the edge: still refused


# Tool documents name their own schema (a runtime profile declares none): the live-run
# preflight profiles (R3-GPU-PREFLIGHT, ``extra=forbid``) are not runtime profiles.
TOOL_SCHEMAS = frozenset({"gpu-preflight-profile/1"})


def test_every_correction_profile_declares_the_placement_key() -> None:
    profiles = [
        path
        for path in sorted(tracked_configs(ROOT, "*.yaml"))
        # configs/overlays/ holds key fragments to apply to a profile, not profiles.
        if path.parent.name not in {"evaluation", "hosts", "overlays"}
        and not path.name.endswith(".local.yaml")
        and not is_non_runtime(path.as_posix())
    ]
    checked = 0
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("schema") in TOOL_SCHEMAS:
            continue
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
    # 1 object x (1 call + 1 repair) x 60 s = 120 s of the 240 s stage budget.
    assert (placement["max_placements_per_audit"], placement["request_timeout_seconds"]) == (
        1,
        60.0,
    )
    assert RuntimeSettings.model_validate(payload).placement_planning is not None
    # The widest call the vision timeout allows (120 s) needs 1 x 2 x 120 = 240 s. R3-CI-FIX11:
    # the bound is strict (the runtime never admits a worst case equal to the remaining budget),
    # so the 240 s stage is refused and one second more is accepted.
    widest = copy.deepcopy(payload)
    widest["placement_planning"]["request_timeout_seconds"] = 120.0
    with pytest.raises(ValueError, match="must stay below the correction planning stage deadline"):
        RuntimeSettings.model_validate(widest)
    widest["correction"]["service"]["planning_timeout_seconds"] = 241.0
    assert RuntimeSettings.model_validate(widest).placement_planning is not None
    tighter = copy.deepcopy(widest)
    tighter["correction"]["service"]["planning_timeout_seconds"] = 239.0
    with pytest.raises(ValueError, match="planning stage deadline"):
        RuntimeSettings.model_validate(tighter)
    # Without a repair the same call needs only 120 s: the bound counts repairs, and the
    # stage still honours the planner deadline (180 s) that is its own lower bound.
    no_repair = copy.deepcopy(tighter)
    no_repair["placement_planning"]["max_schema_repairs"] = 0
    assert RuntimeSettings.model_validate(no_repair).placement_planning is not None


@pytest.mark.parametrize("value", [2, 3, MAX_PLACEMENT_GROUPS])
@pytest.mark.parametrize("profile", [EXAMPLE_PROFILE, CORRECTION_PROFILE])
def test_c2r4_h2_placement_capacity_is_pinned_to_one_object(profile: str, value: int) -> None:
    """H2: autonomous placement is single-object, so a larger value fails at load, loudly.

    The field accepts the wire range 1-8 while planning behaves as 1 for every value; a value
    above the implemented capacity is refused by name as "not implemented" (decision 315: the
    capability gap is stated, not hidden behind a schema clamp). Decision 282b keeps it: the
    automatic ``vlm_reading`` planner places every kind without this setting.
    """
    payload = _example_payload(profile)
    assert payload["placement_planning"]["max_placements_per_audit"] == 1
    payload["placement_planning"]["max_placements_per_audit"] = value
    with pytest.raises(ValueError, match=r"max_placements_per_audit \d is not implemented"):
        RuntimeSettings.model_validate(payload)
    payload["placement_planning"]["max_placements_per_audit"] = 0
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        RuntimeSettings.model_validate(payload)
    payload["placement_planning"]["max_placements_per_audit"] = 1
    settings = RuntimeSettings.model_validate(payload)
    assert settings.placement_planning is not None
    limits = placement_limits_from_settings(settings.placement_planning)
    assert limits is not None and limits.max_placements_per_audit == 1


def test_c2r4_h2_every_tracked_profile_declares_one_placement_object() -> None:
    checked = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if path.name.endswith(".local.yaml"):
            continue
        block = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("placement_planning")
        if isinstance(block, dict):
            assert block["max_placements_per_audit"] == 1, path.name
            checked += 1
    assert checked >= 3


@pytest.mark.parametrize(
    "field,value",
    [
        ("enabled", False),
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
        ({"max_placements_per_audit": 2}, "is not implemented"),
        ({"max_placements_per_audit": 9}, "less than or equal"),
        ({"request_timeout_seconds": 121.0}, "vision request timeout"),
        ({"max_occlusion_fraction": "0.3"}, "valid number"),
        ({"host_match_min_iou": 0.0}, "greater than 0"),
        ({"host_match_min_iou": 1.5}, "less than or equal to 1"),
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
    no_iou = copy.deepcopy(payload)
    del no_iou["placement_planning"]["host_match_min_iou"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(no_iou)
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
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        # configs/overlays/ holds key fragments to apply to a profile, not profiles.
        if (
            path.parent.name in {"evaluation", "hosts", "overlays"}
            or path.name.endswith(".local.yaml")
            or is_non_runtime(path.as_posix())
        ):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("schema") in TOOL_SCHEMAS:
            continue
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
    # F4 enables reviewed proposals on linux-h200, so a single-host example keeps the null case.
    disabled_profile = "configs/r1-white-mug-e2e.example.yaml"
    assert {"configs/dev.yaml", disabled_profile} <= set(profiles)
    disabled = load_runtime_settings(disabled_profile, ROOT).settings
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

    # H2: the one-object capacity is the safety invariant (a named "not implemented" refusal),
    # the schema ceiling is the wire bound.
    autonomous = observation_module.MAX_AUTONOMOUS_PLACEMENT_GROUPS
    assert autonomous == 1
    assert upper("max_placements_per_audit") == MAX_PLACEMENT_GROUPS
    assert autonomous <= MAX_PLACEMENT_GROUPS
    assert "max_added_instances" not in fields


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
        guard = resolved.settings.placement_semantic_guard
        assert guard is not None
        # The dev profile enables automatic ADD with ordinal requests and the any-language
        # count reading (decision 282d), which only the planner reads.
        correction = resolved.settings.correction
        assert correction is not None
        automatic = correction.review.automatic_add
        assert automatic is not None
        assert runtime.auditor._placement == placement_limits_from_settings(
            changed,
            guard,
            ordinal_requests=True,
            count_reading=True,
            max_context_bytes=automatic.max_placement_context_bytes,
            planning_budget_seconds=correction.service.planning_timeout_seconds,
        )
        # D6: the configured context bound reaches the auditor (decision 282b); Q4: the
        # planning stage deadline bounds the placement calls.
        placed = runtime.auditor._placement
        assert placed is not None and placed.max_context_bytes == 4096
        assert placed.planning_budget_seconds == 720.0
        assert runtime.auditor._placement is not None
        assert runtime.auditor._placement.ordinal_requests is True
        assert runtime.auditor._placement.count_reading is True
        assert runtime.auditor._placement.max_occlusion_fraction == 0.05
        # R3: the configured veto table reaches the auditor, not the empty default.
        assert runtime.auditor._placement != placement_limits_from_settings(changed)
        assert "animal" in runtime.auditor._placement.semantic_vetoes.related_terms("dog")
    finally:
        runtime.close()


def test_placement_group_is_an_immutable_value() -> None:
    group = PlacementGroup(0, "cat", (2,), (0,), (3,))
    assert group.required_total == 1 and group.relation is None
    with pytest.raises(AttributeError):
        group.target = "dog"  # type: ignore[misc]


PAIR_PROMPT = "Exactly two cups, the cups are lakeside"
PAIR_ITEMS = [("count", "Exactly two cups"), ("attribute", "the cups are lakeside")]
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
    proposals = {0: add(first, "Add two lakeside cups."), 1: add(second, "Add the missing cups.")}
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
    assert edit.change_instruction == "Add two lakeside cups. Add the missing cups."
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
        "a cup, the cups are lakeside",
        [("entity", "a cup"), ("attribute", "the cups are lakeside")],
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
        "two boxes, the boxes are coherent",
        [("count", "two boxes"), ("attribute", "the boxes are coherent")],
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


def test_a8_distinct_objects_are_refused_as_a_pair_not_placed_separately() -> None:
    """I1 replaces the Attempt 2 per-object groups: two objects review, never place."""
    ledger = make_ledger("two cups, a plate", [("count", "two cups"), ("entity", "a plate")])
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, MISSING),
        proposals={0: add("cup"), 1: add("the plates")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)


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
        ("cup", "the mug is coherent"),
        ("the cup", "the mug is coherent"),
        ("\uff43\uff55\uff50", "the mug is coherent"),
        ("a Cup", "the mug is coherent"),
        pytest.param("cup", "it is coherent", id="pronoun-only"),
    ],
)
def test_a9_merged_proposal_cannot_ride_on_its_sibling_requirement(
    second: str, attribute: str
) -> None:
    """A8-F1 (Opus): every grouped requirement must name the target itself.

    "the mug is coherent" never names a cup, so adding a cup cannot resolve it; the group is
    refused and the mug keeps its review. A requirement that names the object only by
    a pronoun ("it is coherent") is the recorded cost of the same rule.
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
    """Control for A8-F1: the merge keeps working when both requirements name the cup.

    Since C2R Attempt 5 both texts must also be one parse (same frame and predicate).
    """
    items = [("entity", "a cup is coherent"), ("attribute", "the cup is coherent")]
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
    limits = replace(LIMITS, max_placements_per_audit=8)
    prompt, ledger, answers, plan = _plan(items, proposals, limits)
    assert dict(plan.failures) == dict.fromkeys(proposals, PlacementCode.TARGET_AMBIGUOUS)
    _refused_end_to_end(ledger, answers, proposals, plan, prompt, limits)


@pytest.mark.parametrize("second", ["his cup", "His Cup", "\uff48\uff49\uff53 cup", "his cups"])
def test_a9_an_owner_in_the_target_alone_never_authorizes(second: str) -> None:
    """I4: the model's target text is never the only witness of an owner.

    The ledger's COUNT and ATTRIBUTE texts here name bare cups, so a target that says
    "his cup" is refused (a different spelling of it is a different identity, refused
    by I1 when the proposals disagree).
    """
    ledger, answers, proposals, plan = _pair_case("his cup", second)
    expected = (
        PlacementCode.TARGET_AMBIGUOUS
        if second == "his cups"
        else PlacementCode.COUNT_UNESTABLISHED
    )
    assert dict(plan.failures) == dict.fromkeys((0, 1), expected)
    _refused_end_to_end(ledger, answers, proposals, plan, PAIR_PROMPT)


@pytest.mark.parametrize("second", ["his cup", "His Cup", "\uff48\uff49\uff53 cup"])
def test_a9_the_same_owner_in_every_requirement_merges_and_authorizes(second: str) -> None:
    """Control for I4: the owner is written in determiner position in every text."""
    items = [("count", "His two cups"), ("attribute", "his cups are lakeside")]
    proposals = {0: add("his cup"), 1: add(second)}
    prompt, ledger, answers, plan = _plan(items, proposals)
    (group,) = plan.groups
    assert group.indices == (0, 1) and group.target == "his cup"
    _authorized_end_to_end(ledger, answers, proposals, plan, prompt, PAIR_BOXES[0])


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
        items = [("count", f"Exactly two {plural}"), ("attribute", f"the {singular} is coherent")]
        proposals = {0: add(plural), 1: add(singular)}
    else:
        items = [("entity", f"a {singular}"), ("attribute", f"the {plural} are coherent")]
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
    fixture = yaml.safe_load(
        (ROOT / "configs/evaluation/sprint4-cases.yaml").read_text(encoding="utf-8")
    )
    case = next(item for item in fixture["cases"] if item["case_id"] == "C05")
    items = [(item["kind"], item["text"]) for item in case["requirements"]]
    proposals = {0: add("children"), 1: add("children")}
    if extra is not None:
        items.append(("attribute", extra))
        proposals[len(items) - 1] = add("child")
    prompt = " ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=16)
    answers = verdicts(*(MISSING if index in proposals else SAT for index in range(len(items))))
    limits = LIMITS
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


def _assert_c2r_binding(
    items: list[tuple[str, str]],
    target: str,
    *,
    expected: PlacementCode | None = PlacementCode.COUNT_UNESTABLISHED,
) -> None:
    """Plan and revalidate a hostile reply, including counts outside the add group."""
    prompt = items[0][1]
    for _, text in items[1:]:
        if text not in prompt:
            prompt = f"{prompt}, {text}"
    ledger = make_ledger(prompt, items, max_excerpt_units=24)
    answers = verdicts(MISSING, *(ABSENT if kind == "negative" else SAT for kind, _ in items[1:]))
    proposals = {0: add(target)}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    forbidden = tuple(i for i, (kind, _) in enumerate(items) if kind == "negative")
    keeps = tuple(i for i in range(1, len(items)) if i not in forbidden)
    group = (
        plan.groups[0]
        if plan.groups
        else PlacementGroup(
            slot=0,
            target=target,
            indices=(0,),
            keep_indices=keeps,
            forbidden_indices=forbidden,
            required_total=2,
        )
    )
    raw = _pair_reply(ledger, group, PAIR_BOXES[0])
    if forbidden:
        raw["forbidden_conflict"] = "none"
    if keeps:
        raw["keep"] = {
            f"k{position}": {"item": items[index][1], "boxes": [[0, 800, 1000, 1000]]}
            for position, index in enumerate(keeps)
        }
    reply = parse_placement_reply(ledger, group, LIMITS, raw)
    decision = validate_placement(ledger, group, reply, LIMITS)
    assert decision.code is expected
    outcome = finalize_placements(plan, (decision,), LIMITS)
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    assert reconcile_audit_plan(ledger, audit).edit_authorized is (expected is None)
    if expected is None:
        assert not plan.failures and group.required_total == 2
    else:
        assert dict(plan.failures) == {0: expected} and not audit.edits


@pytest.mark.parametrize(
    "count,target,counted,expected",
    [
        ("his two cups", "her cup", None, PlacementCode.COUNT_UNESTABLISHED),
        ("her two cups", "her cup", 2, None),
        # trusted_count reads a bare count for an owned target; I4 refuses the plan
        # because the count does not carry the owner the target claims.
        ("two cups", "her cup", 2, PlacementCode.COUNT_UNESTABLISHED),
        ("these two cups", "that cup", None, PlacementCode.COUNT_UNESTABLISHED),
        ("his two cups", "cup", None, PlacementCode.COUNT_UNESTABLISHED),
    ],
)
def test_c2r_count_identity_determiner_reconcile(
    count: str,
    target: str,
    counted: int | None,
    expected: PlacementCode | None,
) -> None:
    assert trusted_count(count, target) == counted
    _assert_c2r_binding(
        [("attribute", f"{target} is coherent"), ("count", count)], target, expected=expected
    )


@pytest.mark.parametrize(
    "negative,expected",
    [
        ("without any c\u0443ps", PlacementCode.COUNT_UNESTABLISHED),
        ("without any c\u03c5ps", PlacementCode.COUNT_UNESTABLISHED),
        ("without any \uff43\uff55\uff50\uff53", PlacementCode.CONFLICTS_WITH_NEGATION),
        ("without any plates", None),
    ],
)
def test_c2r_negative_non_latin_letters_reconcile(
    negative: str,
    expected: PlacementCode | None,
) -> None:
    _assert_c2r_binding([("count", "two cups"), ("negative", negative)], "cup", expected=expected)


def test_c2r_non_ascii_group_text_is_uncertain_not_a_negation_conflict() -> None:
    """I2: a non-ASCII letter in a group text reviews; it is not read as a negation."""
    _assert_c2r_binding(
        [("attribute", "cup is caf\u00e9 coherent"), ("count", "two cups")],
        "cup",
        expected=PlacementCode.COUNT_UNESTABLISHED,
    )


@pytest.mark.parametrize("numeric", ["\u00b2", "\u2082", "\u2461", "\u2169"])
@pytest.mark.parametrize("slot", ["count", "entity", "target"])
def test_c2r_raw_numeric_slots_reconcile(numeric: str, slot: str) -> None:
    if slot == "count":
        text = f"2{numeric} cups" if numeric != "\u2169" else f"two cups {numeric}"
        target = "cup x" if numeric == "\u2169" else "cup"
        assert trusted_count(text, target) is None
        _assert_c2r_binding([("count", text)], target)
    elif slot == "entity":
        _assert_c2r_binding(
            [("count", f"two cups on the table {numeric}"), ("entity", f"the table {numeric}")],
            "cup",
        )
    else:
        _assert_c2r_binding([("count", "two cups x")], f"cup {numeric}")


def _assert_c2r_hostile_pair(items: list[tuple[str, str]], targets: tuple[str, str]) -> None:
    proposals = {i: add(target) for i, target in enumerate(targets)}
    prompt, ledger, answers, plan = _plan(items, proposals)
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)
    decisions = []
    for slot, (target, boxes) in enumerate(zip(targets, PAIR_BOXES, strict=True)):
        group = PlacementGroup(
            slot=slot,
            target=target,
            indices=(slot,),
            keep_indices=(1 - slot,),
            forbidden_indices=(),
            required_total=2 if items[0][0] == "count" else 1,
        )
        raw = _pair_reply(ledger, group, boxes[: group.required_total])
        reply = parse_placement_reply(ledger, group, LIMITS, raw)
        decision = validate_placement(ledger, group, reply, LIMITS)
        if items[0][0] != "count":
            assert decision.code is None
        decisions.append(decision)
    outcome = finalize_placements(plan, tuple(decisions), LIMITS)
    assert not outcome.accepted()
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    assert not audit.edits and not reconcile_audit_plan(ledger, audit).edit_authorized


@pytest.mark.parametrize("prefix", ["grand", "school", "god"])
def test_c2r_compound_irregular_pair_reconcile(prefix: str) -> None:
    _assert_c2r_hostile_pair(
        [("count", f"two {prefix}children"), ("attribute", f"the {prefix}child is smiling")],
        (f"{prefix}children", f"{prefix}child"),
    )


def test_c2r_compound_forms_only_refuse_and_have_a_prefix_bound() -> None:
    from image_correction.observation_audit import _word_forms

    assert "grandchild" in _word_forms("grandchildren", compound_irregular=True)
    assert "grandchild" not in _word_forms("grandchildren")
    assert "polouse" not in _word_forms("police", compound_irregular=True)
    assert trusted_count("two grandchildren", "grandchild") is None
    _assert_c2r_binding(
        [("attribute", "grandchild is coherent"), ("count", "two grandchildren")], "grandchild"
    )
    _assert_c2r_binding(
        [("count", "two cups"), ("negative", "without police")], "cup", expected=None
    )


def test_c2r_raw_entity_numeric_evidence_is_not_erased_by_count_tail() -> None:
    _assert_c2r_binding(
        [("count", "two cups on the table x"), ("entity", "the table \u2169")], "cup"
    )


def test_c2r_hostile_possessive_pair_with_valid_decisions_reconcile() -> None:
    _assert_c2r_hostile_pair(
        [("entity", "his cup"), ("attribute", "her cup is coherent")], ("his cup", "her cup")
    )


def test_c2r_men_man_boundary_reconcile() -> None:
    assert trusted_count("two men", "man") == 2
    _assert_c2r_hostile_pair(
        [("count", "two men"), ("attribute", "the man is smiling")], ("men", "man")
    )


def _c2r_style(text: str, variant: int) -> str:
    if variant == 1:
        return text.upper()
    if variant == 2:
        return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in text)
    if variant == 3:
        return "".join(c.upper() if i % 2 else c for i, c in enumerate(text))
    return text


def _c2r_boxes(slot: int, total: int) -> list[list[int]]:
    """Disjoint synthetic boxes for one group, up to the largest total the tests use."""
    row = PAIR_BOXES[slot % 2]
    boxes = [*row, [700, row[0][1], 800, row[0][3]]]
    assert total <= len(boxes)
    return boxes[:total]


def _c2r_run(
    items: list[tuple[str, str]],
    targets: dict[int, str],
    limits: PlacementLimits = LIMITS,
) -> tuple[PlacementPlan, PlacementOutcome, bool]:
    """Exercise all six stages, including hostile replies after planning refuses.

    A caller-built group stands in for every proposal that planning did not group, so a
    refused plan is also run through reply parsing, validation, finalizing, assembly and
    reconciliation. Returns the plan, the finalized outcome and whether the edit is
    authorized.
    """
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=64)
    answers = verdicts(
        *(
            MISSING if i in targets else ABSENT if kind == "negative" else SAT
            for i, (kind, _) in enumerate(items)
        )
    )
    proposals = {i: add(target) for i, target in targets.items()}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=limits
    )
    groups = list(plan.groups)
    covered = {i for group in groups for i in group.indices}
    for index, target in targets.items():
        if index not in covered:
            groups.append(
                PlacementGroup(
                    slot=len(groups),
                    target=target,
                    indices=(index,),
                    keep_indices=tuple(
                        i for i, (kind, _) in enumerate(items) if i != index and kind != "negative"
                    ),
                    forbidden_indices=tuple(
                        i for i, (kind, _) in enumerate(items) if kind == "negative"
                    ),
                    required_total=2 if items[index][0] == "count" else 1,
                )
            )
    decisions = []
    for group in groups:
        raw = _pair_reply(ledger, group, _c2r_boxes(group.slot, group.required_total))
        if group.forbidden_indices:
            raw["forbidden_conflict"] = "none"
        if group.keep_indices:
            raw["keep"] = {
                f"k{n}": {"item": items[i][1], "boxes": [[0, 800, 1000, 1000]]}
                for n, i in enumerate(group.keep_indices)
            }
        reply = parse_placement_reply(ledger, group, limits, raw)
        decisions.append(validate_placement(ledger, group, reply, limits))
    outcome = finalize_placements(plan, tuple(decisions), limits)
    audit = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    return plan, outcome, reconcile_audit_plan(ledger, audit).edit_authorized


def _c2r_authorization(items: list[tuple[str, str]], targets: dict[int, str]) -> tuple[bool, int]:
    plan, _, authorized = _c2r_run(items, targets)
    return authorized, sum(group.required_total for group in plan.groups)


def _authorizes(items: list[tuple[str, str]], targets: dict[int, str]) -> bool:
    """Whether the six-stage run authorizes an edit; a ledger-boundary rejection does not."""
    try:
        return _c2r_run(items, targets)[2]
    except (ValueError, StopIteration):
        # The requirement ledger itself refused the text (or no planner segment holds it),
        # so nothing downstream can authorize.
        return False


_C2R_IDENTITY_DETERMINERS = sorted(observation_module._NOMINAL_DETERMINERS - {"a", "an", "the"})


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    requirement=st.sampled_from(_C2R_IDENTITY_DETERMINERS),
    count=st.sampled_from(_C2R_IDENTITY_DETERMINERS),
    target=st.sampled_from(_C2R_IDENTITY_DETERMINERS),
    styles=st.tuples(st.integers(0, 3), st.integers(0, 3), st.integers(0, 3)),
    kind=st.sampled_from(["attribute", "entity"]),
)
def test_c2r_g1_identity_triples_property(
    requirement: str, count: str, target: str, styles: tuple[int, int, int], kind: str
) -> None:
    req = _c2r_style(
        f"{requirement} cup" + (" is coherent" if kind == "attribute" else ""), styles[0]
    )
    authorized, total = _c2r_authorization(
        [(kind, req), ("count", _c2r_style(f"{count} two cups", styles[1]))],
        {0: _c2r_style(f"{target} cup", styles[2])},
    )
    if requirement != count or count != target:
        assert not authorized and total == 0
    if count != target:
        assert (
            trusted_count(
                _c2r_style(f"{count} two cups", styles[1]),
                _c2r_style(f"{target} cup", styles[2]),
            )
            is None
        )


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    owners=st.tuples(
        st.sampled_from(_C2R_IDENTITY_DETERMINERS), st.sampled_from(_C2R_IDENTITY_DETERMINERS)
    ),
    target=st.sampled_from(_C2R_IDENTITY_DETERMINERS),
    variant=st.sampled_from((0, 1, 3)),
)
def test_c2r_g1_every_grouped_requirement_property(
    owners: tuple[str, str], target: str, variant: int
) -> None:
    # One frame, no count lead and ASCII case variants: only I4 can distinguish owners.
    items = [
        ("attribute", _c2r_style(owners[0] + " cup is coherent", variant)),
        ("attribute", _c2r_style(owners[1] + " cup was coherent", variant)),
    ]
    named = _c2r_style(target + " cup", variant)
    authorized, total = _c2r_authorization(items, {0: named, 1: named})
    if any(owner != target for owner in owners):
        assert not authorized and total == 0
    else:
        assert authorized and total == 1


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    owner=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8),
    apostrophe=st.sampled_from(["'", "\u2019", "\u02bc", "\u2018", "`", "\u2032", "\uff07"]),
    variant=st.integers(0, 3),
)
def test_c2r_g1_genitive_property(owner: str, apostrophe: str, variant: int) -> None:
    assert not _c2r_authorization(
        [
            ("attribute", _c2r_style(owner + apostrophe + "s cup is coherent", variant)),
            ("count", "two cups"),
        ],
        {0: "cup"},
    )[0]


@pytest.mark.parametrize("variant", range(4))
@pytest.mark.parametrize(
    "requirement,count,target",
    [
        ("her", "his", "his"),
        ("his", "her", "her"),
        ("this", "those", "those"),
        ("my", "their", "their"),
        ("her", "her", "her"),
    ],
)
def test_c2r_g1_trusted_owner_siblings(
    variant: int, requirement: str, count: str, target: str
) -> None:
    authorized, total = _c2r_authorization(
        [
            ("attribute", _c2r_style(f"{requirement} cup is coherent", variant)),
            ("count", _c2r_style(f"{count} two cups", variant)),
        ],
        {0: _c2r_style(f"{target} cup", variant)},
    )
    # Variant 2 spells every word in full-width letters, which I2 sends to review.
    assert authorized is (requirement == count == target and variant != 2)
    assert total == (2 if authorized else 0)


@pytest.mark.parametrize("variant", range(4))
def test_c2r_g1_casefold_count_authority(variant: int) -> None:
    assert trusted_count(_c2r_style("his two cups", variant), "her cup") is None
    assert trusted_count(_c2r_style("her two cups", variant), "her cup") == 2


@pytest.mark.parametrize(
    "mark",
    [
        "\u200b",
        "\u200d",
        "\u200c",
        "\u00ad",
        "\u2060",
        "\u200e",
        "\ufe0f",
        "\U000e0075",
        "\u0338",
        "\u0303",
        "\u0080",
        "\u3164",
    ],
)
@pytest.mark.parametrize("first", [False, True])
def test_c2r_g2_every_negative_is_checked(mark: str, first: bool) -> None:
    negatives = [("negative", "without any c" + mark + "ups"), ("negative", "without plates")]
    if not first:
        negatives.reverse()
    assert not _c2r_authorization([("count", "two cups"), *negatives], {0: "cup"})[0]


@pytest.mark.parametrize(
    "pair",
    [
        ("dice", "die"),
        ("cacti", "cactus"),
        ("exwives", "exwife"),
        ("dogs", "animal"),
        ("kine", "cow"),
        ("aices", "aex"),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_c2r_g3_unresolved_identity_siblings(pair: tuple[str, str], reverse: bool) -> None:
    """I1: two objects never place, so no spelling relation has to be proven."""
    plural, singular = pair
    items = [("count", "two " + plural), ("attribute", singular + " is coherent")]
    targets = {0: plural, 1: singular}
    if reverse:
        items.reverse()
        targets = {0: singular, 1: plural}
    assert not _c2r_authorization(items, targets)[0]
    # The same singular proposal beside a count of an unrelated spelling is I3: the plural
    # COUNT is an unbound quantity and the plan reviews (Opus A2 mutant MB).
    single = {0 if reverse else 1: singular}
    assert not _c2r_authorization(items, single)[0]


@pytest.mark.parametrize("owner", ["John's", "Mary\u2019s", "John\u02bcs"])
def test_c2r_g1_genitive_owner_cannot_be_discarded(owner: str) -> None:
    assert not _c2r_authorization(
        [("attribute", owner + " cup is coherent"), ("count", "two cups")], {0: "cup"}
    )[0]


@pytest.mark.parametrize("character", ["\u2019", "\u2605", "\u00a0"])
def test_c2r_g2_punctuation_symbols_spaces_review(character: str) -> None:
    """I2 narrows Attempt 2: a NEGATIVE may use only the closed alphabet.

    A non-ASCII symbol or space in a NEGATIVE is uncertain, so the plan reviews; the one
    non-ASCII form the grammar needs is the curly apostrophe of a contraction.
    """
    assert not _c2r_authorization(
        [("count", "two cups"), ("negative", "without " + character + " plates")], {0: "cup"}
    )[0]


@pytest.mark.parametrize("apostrophe", ["'", "\u2019"])
def test_c2r_g2_contraction_in_a_negative_stays_supported(apostrophe: str) -> None:
    negative = f"plates don{apostrophe}t belong here"
    assert _c2r_authorization([("count", "two cups"), ("negative", negative)], {0: "cup"})[0]


# Attempt 3 (redesign, decision 130). Each review reproduction is an end-to-end row, run
# through placement_groups, the reply parse, validate_placement, finalize_placements,
# assemble_audit_plan and reconcile_audit_plan by ``_c2r_run``. Every row must refuse.
_SOL_HEADS = ("cup", "cat", "plate", "table", "book", "tree", "house", "child")
_REVIEW_REPRODUCTIONS: list[tuple[str, list[tuple[str, str]], dict[int, str]]] = [
    # Opus round 1, F1: the owner is witnessed only by the model's target.
    ("opus-a1-f1-r1", [("attribute", "her cup is red"), ("count", "his two cups")], {0: "his cup"}),
    (
        "opus-a1-f1-reversed",
        [("attribute", "his cup is red"), ("count", "her two cups")],
        {0: "her cup"},
    ),
    ("opus-a1-f1-entity", [("entity", "his cup"), ("count", "her two cups")], {0: "her cup"}),
    (
        "opus-a1-f1-demonstrative",
        [("attribute", "this cup is red"), ("count", "those two cups")],
        {0: "those cups"},
    ),
    (
        "opus-a1-f1-my-their",
        [("attribute", "my cup is red"), ("count", "their two cups")],
        {0: "their cup"},
    ),
    (
        "opus-a1-f1-shrunk",
        [("attribute", "its cup is red"), ("count", "these two cups")],
        {0: "these cup"},
    ),
    # Opus round 2, F1: an owner written after the noun, or no owner at all.
    (
        "opus-a2-f1-of-hers",
        [("attribute", "the cup of hers is red"), ("count", "his two cups")],
        {0: "his cup"},
    ),
    (
        "opus-a2-f1-that-is-hers",
        [("attribute", "the cup that is hers is red"), ("count", "his two cups")],
        {0: "his cup"},
    ),
    (
        "opus-a2-f1-of-johns",
        [("attribute", "the cup of John's is red"), ("count", "his two cups")],
        {0: "his cup"},
    ),
    (
        "opus-a2-f1-belongs-to",
        [("attribute", "the red cup belongs to her"), ("count", "his two cups")],
        {0: "his cup"},
    ),
    (
        "opus-a2-f1-article",
        [("attribute", "a cup is red"), ("count", "his two cups")],
        {0: "his cup"},
    ),
    ("opus-a2-f1-bare", [("attribute", "cup is red"), ("count", "his two cups")], {0: "his cup"}),
    # Found by this attempt's 3000-example exploration of the I4 property: an owner stated
    # by the requirement alone, beside a bare count and a bare target.
    (
        "a3-explore-owned-requirement-bare-target",
        [("attribute", "his cup is red"), ("count", "two cups")],
        {0: "cup"},
    ),
    # Opus round 2, mutant MA: only the first matching occurrence was checked.
    (
        "opus-a2-ma-second-occurrence",
        [("attribute", "her cup and his cup are red"), ("count", "her two cups")],
        {0: "her cup"},
    ),
    # Opus round 2, mutant MB: an unbound count of the singular's plural spelling.
    ("opus-a2-mb-unbound-count", [("count", "two dice"), ("attribute", "die is red")], {1: "die"}),
    # Opus round 2, F2: ASCII controls and DEL split a word like U+0080.
    *(
        (
            f"opus-a2-f2-negative-{ord(control):#04x}",
            [("count", "two cups"), ("negative", f"without any c{control}ups")],
            {0: "cup"},
        )
        for control in ("\x00", "\x08", "\x1b", "\x1f", "\x7f")
    ),
    *(
        (
            f"opus-a2-f2-count-{ord(control):#04x}",
            [("attribute", "the cup is red"), ("count", f"two c{control}ups")],
            {0: "cup"},
        )
        for control in ("\x00", "\x7f")
    ),
    # Sol round 2, F1: a punctuation mark inside the plural of the target.
    *(
        (
            f"sol-a2-f1-{head}-{mark!r}",
            [("attribute", f"{head} is red"), ("count", f"two {head[0]}{mark}{head[2:]}s")],
            {0: head},
        )
        for head in _SOL_HEADS
        for mark in ("?", "-", ".", "'")
    ),
    # Sol round 1, F2 and the residuals of both Opus rounds: two objects never place.
    *(
        (
            f"two-objects-{plural}-{singular}",
            [("count", f"two {plural}"), ("attribute", f"{singular} is red")],
            {0: plural, 1: singular},
        )
        for plural, singular in (
            ("dice", "die"),
            ("cacti", "cactus"),
            ("exwives", "exwife"),
            ("dogs", "animal"),
            ("kine", "cow"),
            ("aices", "aex"),
            ("children", "child"),
            ("grandchildren", "grandchild"),
        )
    ),
    # Opus round 2, mutant MC: individually valid red cup and cup are still two groups.
    (
        "opus-a2-mc-red-cup-and-cup",
        [("entity", "a red cup"), ("entity", "a cup")],
        {0: "red cup", 1: "cup"},
    ),
]


@pytest.mark.parametrize(
    "items,targets",
    [pytest.param(items, targets, id=name) for name, items, targets in _REVIEW_REPRODUCTIONS],
)
def test_c2r3_every_review_reproduction_refuses_end_to_end(
    items: list[tuple[str, str]], targets: dict[int, str]
) -> None:
    plan, outcome, authorized = _c2r_run(items, targets)
    assert not authorized
    assert not plan.groups and plan.failures
    assert not outcome.accepted()


def test_c2r3_the_sol_sibling_sweep_has_32_distinct_cases() -> None:
    sweep = [row for row in _REVIEW_REPRODUCTIONS if row[0].startswith("sol-a2-f1-")]
    assert len(sweep) == 32 and len({row[0] for row in sweep}) == 32
    texts = {row[1][1][1] for row in sweep}
    assert "two c?ps" in texts and "two c-ts" in texts and len(texts) == 32


def test_c2r3_ascii_controls_reach_the_pipeline_and_refuse_with_the_closed_alphabet() -> None:
    """The control-character rows are not ledger rejections: the plan itself refuses."""
    for control in ("\x00", "\x7f"):
        text = f"without any c{control}ups"
        ledger = make_ledger(f"two cups, {text}", [("count", "two cups"), ("negative", text)])
        plan = placement_groups(
            ledger=ledger,
            verdicts=verdicts(MISSING, ABSENT),
            proposals={0: add("cup")},
            policy=approved(),
            limits=LIMITS,
        )
        assert not plan.groups and dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


def test_c2r3_controls_that_keep_authorizing() -> None:
    """Over-refusal guards: the shapes the redesign must not refuse."""
    # C02, real texts: a measure phrase counts no object and the balcony is the target.
    assert _c2r_run(
        [
            ("count", "The lakeside house remains two stories tall."),
            ("entity", "The house has a coherent balcony."),
        ],
        {1: "balcony"},
    )[2]
    # A single object with no count and a present host.
    assert _c2r_run([("entity", "a bench"), ("entity", "a cat")], {1: "cat"})[2]
    # The same owner in determiner position everywhere.
    assert _c2r_run(
        [("attribute", "her cup is coherent"), ("count", "her two cups")], {0: "her cup"}
    )[2]
    # Case and an article are normalization: two spellings of one object merge (one parse).
    plan = _c2r_run(
        [("entity", "a cup is coherent"), ("attribute", "the cup is coherent")],
        {0: "cup", 1: "The Cup"},
    )[0]
    assert [group.indices for group in plan.groups] == [(0, 1)]
    # A plural is another spelling: I1 sends "cup" and "cups" to review.
    plan = _c2r_run(
        [("entity", "a cup"), ("attribute", "the cups are coherent")], {0: "cup", 1: "the cups"}
    )[0]
    assert not plan.groups


def test_c2r3_c05_children_spellings_merge_into_one_group() -> None:
    items = [
        ("count", "Exactly three children are present."),
        ("event", "The three children are playing together."),
        ("attribute", "Children are coherent."),
    ]
    proposals = {0: add("children"), 1: add("the children"), 2: add("Children")}
    limits = LIMITS
    prompt, ledger, answers, plan = _plan(items, proposals, limits)
    (group,) = plan.groups
    assert group.indices == (0, 1, 2) and group.required_total == 3
    boxes = [[100, 100, 200, 200], [400, 100, 500, 200], [700, 100, 800, 200]]
    _authorized_end_to_end(ledger, answers, proposals, plan, prompt, boxes, limits)


def test_c2r3_validate_placement_pins_the_group_to_the_trusted_text() -> None:
    """A caller-forged total, relation or anchor is refused by the rebinding."""
    ledger = make_ledger(
        "two cups, a table", [("count", "two cups"), ("entity", "a table")], max_excerpt_units=8
    )
    forged = PlacementGroup(
        slot=0,
        target="cup",
        indices=(0,),
        keep_indices=(1,),
        forbidden_indices=(),
        required_total=1,
        visible_keep_indices=(),
    )
    raw = _pair_reply(ledger, forged, PAIR_BOXES[0][:1])
    reply = parse_placement_reply(ledger, forged, LIMITS, raw)
    assert (
        validate_placement(ledger, forged, reply, LIMITS).code is PlacementCode.COUNT_UNESTABLISHED
    )
    honest = replace(forged, required_total=2)
    reply = parse_placement_reply(
        ledger, honest, LIMITS, _pair_reply(ledger, honest, PAIR_BOXES[0])
    )
    assert validate_placement(ledger, honest, reply, LIMITS).code is None
    anchored = replace(honest, relation="on", anchor_name="table")
    raw = _pair_reply(ledger, anchored, PAIR_BOXES[0])
    raw["keep"]["k0"]["boxes"] = [TABLE]
    raw["anchor"] = table_anchor()
    reply = parse_placement_reply(ledger, anchored, LIMITS, raw)
    decision = validate_placement(ledger, anchored, reply, LIMITS)
    assert decision.code is PlacementCode.RELATION_UNESTABLISHED


@pytest.mark.parametrize(
    "text",
    ["a cup holder", "the coherent cup handle is chipped", "a cup of tea", "a cup saucer"],
)
def test_c2r3_i5_rows_a_group_text_whose_subject_is_not_the_whole_target_refuses(
    text: str,
) -> None:
    plan, _, authorized = _c2r_run([("entity", text), ("entity", "a table")], {0: "cup"})
    assert not authorized and dict(plan.failures) == {0: PlacementCode.COUNT_UNESTABLISHED}


def test_c2r3_a_count_outside_the_group_that_names_a_fragment_refuses() -> None:
    """I5 on the bound count: "two cup handles" is not a count of cups (head rule)."""
    assert not _c2r_run(
        [("attribute", "the cup is coherent"), ("count", "two cup handles")], {0: "cup"}
    )[2]


# Attempt 3 property domains are drawn independently of the code under test: plain word
# lists below, an ASCII oracle for I2 and a hand-written owner oracle for I4.
_NOUN_POOL = (
    "cup", "plate", "bench", "lamp", "chair", "bowl", "tree", "dog", "cat", "child",
    "children", "die", "dice", "cactus", "cacti", "animal", "cow", "kine", "tooth", "teeth",
    "box", "boxes", "wolf", "wolves", "man", "men", "table", "car", "key", "book",
)  # fmt: skip
_COLOURS = ("coherent", "intact", "lakeside")
_SPELLINGS = (
    lambda noun: noun,
    lambda noun: f"the {noun}",
    lambda noun: noun.upper(),
    lambda noun: noun.capitalize(),
    lambda noun: f"a {noun}",
)


def _noun_key(spelling: str) -> str:
    words = spelling.casefold().split()
    return " ".join(words[1:] if words[0] in {"a", "an", "the"} else words)


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    nouns=st.lists(st.sampled_from(_NOUN_POOL), min_size=2, max_size=4),
    spellings=st.lists(st.integers(0, len(_SPELLINGS) - 1), min_size=4, max_size=4),
)
def test_c2r3_i1_random_multi_group_plans_never_authorize(
    nouns: list[str], spellings: list[int]
) -> None:
    """I1: two or more proposals that name different nouns never place, whatever the nouns.

    The distinct count is computed by the test from casefolded, article-free spellings.
    Equal spellings must still merge into one group (C05) and may then authorize.
    """
    items: list[tuple[str, str]] = []
    targets: dict[int, str] = {}
    # Distinct texts of one parse (C2R Attempt 5 compares whole parses), so equal nouns
    # can merge and only the target identities decide the I1 outcome.
    shapes = (
        "a {noun} is coherent",
        "the {noun} was coherent",
        "a {noun} was coherent",
        "the {noun} is coherent",
    )
    for position, noun in enumerate(nouns):
        spelling = _SPELLINGS[spellings[position]](noun)
        items.append(
            ("entity" if position % 2 == 0 else "attribute", shapes[position].format(noun=noun))
        )
        targets[position] = spelling
    limits = replace(LIMITS, max_placements_per_audit=MAX_PLACEMENT_GROUPS)
    plan, outcome, authorized = _c2r_run(items, targets, limits)
    distinct = {_noun_key(target) for target in targets.values()}
    assert len(plan.groups) <= 1 and len(outcome.accepted()) <= 1
    if len(distinct) >= 2:
        assert not authorized and not plan.groups and not outcome.accepted()
        assert set(plan.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    else:
        (group,) = plan.groups
        assert group.indices == tuple(range(len(nouns)))


_I2_BASES: tuple[tuple[str, Any], ...] = (
    (
        "without any plates nearby",
        lambda text: ([("count", "two cups"), ("negative", text)], {0: "cup"}),
    ),
    (
        "the cup is coherent",
        lambda text: ([("attribute", text), ("count", "two cups")], {0: "cup"}),
    ),
    (
        "two cups are present",
        lambda text: ([("attribute", "the cup is coherent"), ("count", text)], {0: "cup"}),
    ),
    (
        "The lakeside house remains two stories tall",
        lambda text: (
            [("count", text), ("entity", "The house has a coherent balcony.")],
            {1: "balcony"},
        ),
    ),
)


@pytest.mark.parametrize("base,build", _I2_BASES)
def test_c2r3_i2_clean_texts_are_the_positive_control(base: str, build: Any) -> None:
    items, targets = build(base)
    assert _c2r_run(items, targets)[2]


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    character=st.characters(min_codepoint=0, max_codepoint=0x10FFFF),
    position=st.integers(0, 80),
    template=st.integers(0, len(_I2_BASES) - 1),
)
def test_c2r3_i2_any_character_outside_the_closed_alphabet_never_authorizes(
    character: str, position: int, template: int
) -> None:
    """I2 over the whole code-point range, ASCII included.

    The oracle is the plain ASCII rule: a letter, a digit or a space may sit inside a text,
    and nothing else may (a final period and a contraction apostrophe are the two shapes
    the grammar documents, so they carry no claim here).
    """
    base, build = _I2_BASES[template]
    index = position % (len(base) + 1)
    text = base[:index] + character + base[index:]
    documented = (character == "." and index == len(base)) or (
        character in {"'", chr(0x2019)} and template == 0
    )
    if (character.isascii() and (character.isalnum() or character == " ")) or documented:
        return
    items, targets = build(text)
    assert not _authorizes(items, targets)


_QUANTITIES = (
    "two", "three", "five", "2", "12", "a pair of", "several", "many", "both", "half",
    "a dozen", "a couple of", "double", "twice", "triple", "ten", "100", "no more than 3",
)  # fmt: skip
_OUTSIDER_KINDS = ("entity", "attribute", "count", "relation", "event", "global", "identity")
_TARGETS = ("cup", "plate", "bench", "lamp", "chair", "bowl")
_OUTSIDERS = ("dog", "tree", "horse", "bird", "fish", "sofa")


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    target=st.sampled_from(_TARGETS),
    outsider=st.sampled_from(_OUTSIDERS),
    quantity=st.sampled_from(_QUANTITIES),
    kind=st.sampled_from(_OUTSIDER_KINDS),
    before=st.booleans(),
    form=st.integers(0, 1),
)
def test_c2r3_i3_an_unbound_quantity_never_authorizes(
    target: str, outsider: str, quantity: str, kind: str, before: bool, form: int
) -> None:
    """I3: a quantity of a noun that is not the target reviews, whatever it is spelled."""
    text = f"{quantity} {outsider}s" if form == 0 else f"the {outsider}s number {quantity}"
    group = ("entity", f"a {target}")
    items = [(kind, text), group] if before else [group, (kind, text)]
    assert not _authorizes(items, {1 if before else 0: target})
    # The same plan without the quantity authorizes: the refusal is the quantity's.
    assert _authorizes([group, ("entity", f"a {outsider}")], {0: target})


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    target=st.sampled_from(_TARGETS),
    outsider=st.sampled_from(_OUTSIDERS),
    quantity=st.sampled_from(("2", "two", "3", "three")),
    suffix=st.sampled_from(("", " x", " x2", " 5")),
)
def test_c2r3_i3_a_numeral_anywhere_in_an_outside_text_never_authorizes(
    target: str, outsider: str, quantity: str, suffix: str
) -> None:
    text = f"a {outsider} with {quantity} spots{suffix}"
    items = [("entity", f"a {target}"), ("attribute", text)]
    assert not _authorizes(items, {0: target})


_OWNERS = ("his", "her", "their", "my", "your", "our", "its", "this", "that", "these", "those")
_POST_OWNERS = (None, "of hers", "of John's", "that is hers", "belongs to her", "of mine")
_COUNT_LEAD_OWNERS = frozenset({"his", "her", "their", "its", "these", "those"})


def _with_owner(owner: str | None, text: str) -> str:
    return f"{owner} {text}" if owner else text


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    target_owner=st.sampled_from((None, *_OWNERS)),
    count_owner=st.sampled_from((None, *_OWNERS)),
    attribute_owner=st.sampled_from((None, "a", "the", *_OWNERS)),
    post=st.sampled_from(_POST_OWNERS),
    kind=st.sampled_from(("attribute", "entity")),
)
def test_c2r3_i4_owner_placement_property(
    target_owner: str | None,
    count_owner: str | None,
    attribute_owner: str | None,
    post: str | None,
    kind: str,
) -> None:
    """I4 with random owner placement and a hand-written oracle.

    The oracle: an owner may appear only as a determiner, and when the target, the count
    or the requirement states one, all three state the same one. An article states none.
    """
    suffix = f" {post}" if post else (" is coherent" if kind == "attribute" else "")
    text = _with_owner(attribute_owner, f"cup{suffix}")
    items = [(kind, text), ("count", _with_owner(count_owner, "two cups"))]
    targets = {0: _with_owner(target_owner, "cup")}
    stated = [
        None if owner in {None, "a", "the"} else owner
        for owner in (target_owner, count_owner, attribute_owner)
    ]
    consistent = len(set(stated)) == 1
    authorized = _authorizes(items, targets)
    if post is not None or not consistent:
        assert not authorized
    elif stated[0] is None or stated[0] in _COUNT_LEAD_OWNERS:
        # The other owners ("my", "your", "our", "this", "that") are outside the closed
        # count-lead grammar, so a consistent plan with one of them reviews (no claim).
        assert authorized


_EXTRA_NOUNS = ("handle", "lid", "stand", "holder", "rack", "saucer")
_MODIFIERS = ("coherent", "intact", "lakeside")


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    target=st.sampled_from(_TARGETS),
    extra=st.sampled_from(_EXTRA_NOUNS),
    modifier=st.sampled_from(_MODIFIERS),
    kind=st.sampled_from(("entity", "attribute")),
)
def test_c2r3_i5_a_fragment_of_the_source_noun_never_authorizes(
    target: str, extra: str, modifier: str, kind: str
) -> None:
    """I5: "the cup holder" is a holder, not a cup; a pre-modifier keeps the cup."""
    tail = " is intact" if kind == "attribute" else ""
    fragment = [(kind, f"the {target} {extra}{tail}"), ("entity", "a table")]
    assert not _authorizes(fragment, {0: target})
    modified = [(kind, f"the {modifier} {target}{tail}"), ("entity", "a table")]
    assert _authorizes(modified, {0: target})


# Attempt 4 (H1-H5, decision 130). Every group-bound requirement parses as a whole under
# the closed sentence grammar, and the rows below are the review reproductions. The
# properties draw their domains independently of the grammar: plain word lists, random
# lowercase words and the whole code-point range.
def _authorized_total(
    items: list[tuple[str, str]], targets: dict[int, str], limits: PlacementLimits = LIMITS
) -> int | None:
    """The total of the one authorized group, or None when the six-stage run refuses."""
    try:
        plan, _, authorized = _c2r_run(items, targets, limits)
    except (ValueError, StopIteration):
        return None
    return sum(group.required_total for group in plan.groups) if authorized else None


_SOURCE_NOUNS = ("cup", "cat", "dog", "tree", "child", "person")
_H_ROWS: list[tuple[str, list[tuple[str, str]], dict[int, str]]] = [
    # H1, Opus A3 F1 and Sol A3 F1: a run ending with the target was taken as its subject.
    *(
        (f"h1-{kind}-{text}", [(kind, text)], {0: target})
        for kind, text, target in (
            ("entity", "a stack of cups", "cup"),
            ("entity", "a row of chairs", "chair"),
            ("entity", "a group of children", "children"),
            ("entity", "lots of cups", "cup"),
            ("attribute", "a pile of red books", "red book"),
            ("entity", "a drawing of a cup", "cup"),
            ("entity", "a photo with a cup", "cup"),
            ("entity", "a painting of the cup", "cup"),
            ("attribute", "the handle of the cup is blue", "cup"),
            ("entity", "a cup of tea", "cup"),
            ("entity", "a saucer with a cup", "cup"),
            ("entity", "a cup and a cup", "cup"),
            ("entity", "a red cup and a blue cup", "cup"),
            ("entity", "a cup or a cup", "cup"),
            # The words of a multi-word target must keep their order as the phrase head.
            ("entity", "a cup red", "red cup"),
            ("entity", "a glass wine", "wine glass"),
            ("entity", "a cup handle", "cup"),
        )
    ),
    # H1, Sol A3 F2: quantity nouns that no finite word list names.
    *(
        (f"h1-{article}-{noun}-of-cups-{kind}", [(kind, f"{article} {noun} of cups")], {0: "cup"})
        for noun in (
            "trio",
            "quartet",
            "quintet",
            "sextet",
            "septet",
            "octet",
            "bunch",
            "group",
            "collection",
        )
        for article in ("a", "the")
        for kind in ("entity", "attribute")
    ),
    # H1, Sol A3 F1: ownership and polarity written outside a determiner.
    *(
        (f"h1-{noun}-{index}", [("entity", text.format(noun=noun))], {0: noun})
        for noun in _SOURCE_NOUNS
        for index, text in enumerate(
            (
                "the {noun} is owned by Alice",
                "the {noun} was owned by Mary",
                "the {noun} has been owned by John",
                "the {noun} is belonging to Alice",
                "no {noun}",
                "not a {noun}",
                "without a {noun}",
                "there is no {noun}",
                "a {noun} is not present",
            )
        )
    ),
    # H1, Opus A3 F1: two source noun phrases merged by the model's one target.
    ("h1-red-and-blue", [("entity", "a red cup"), ("entity", "a blue cup")], {0: "cup", 1: "cup"}),
    (
        "h1-left-and-right",
        [("attribute", "the small cup is red"), ("attribute", "the large cup is blue")],
        {0: "cup", 1: "cup"},
    ),
    ("h1-bare-and-red", [("entity", "a cup"), ("entity", "a red cup")], {0: "cup", 1: "cup"}),
    (
        "h1-red-and-blue-attribute",
        [("attribute", "the red cup is chipped"), ("entity", "a blue cup")],
        {0: "cup", 1: "cup"},
    ),
    (
        "h1-count-and-modified",
        [("count", "two cups"), ("entity", "a red cup")],
        {0: "cup", 1: "cup"},
    ),
    # H1: a text that names the target twice, or whose predicate is not one closed frame.
    ("h1-twice-adjective", [("attribute", "the cup is cup")], {0: "cup"}),
    ("h1-twice-run", [("entity", "cup cup")], {0: "cup"}),
    ("h1-twice-has", [("entity", "the cup has a cup")], {0: "cup"}),
    ("h1-twice-copula", [("entity", "a cup is a cup")], {0: "cup"}),
    ("h1-two-adjectives", [("attribute", "the cup is red and tall")], {0: "cup"}),
    ("h1-degree-adverb", [("attribute", "the cup is very red")], {0: "cup"}),
    ("h1-negated-adjective", [("attribute", "the cup is not red")], {0: "cup"}),
    ("h1-verb-with-location", [("entity", "the cup sits on the table")], {0: "cup"}),
    ("h1-event-with-location", [("event", "a cat sleeping on the bench")], {0: "cat"}),
    ("h1-has-a-part", [("entity", "the cup has a handle")], {0: "cup"}),
    ("h1-has-nothing", [("entity", "the house has no balcony")], {0: "balcony"}),
    ("h1-has-two-objects", [("entity", "the house has a balcony and a porch")], {0: "balcony"}),
    ("h1-has-owned", [("entity", "the house has his balcony")], {0: "balcony"}),
    ("h1-location-on-an-entity", [("entity", "a cup on the table")], {0: "cup"}),
    # H3: the measure exemption took an open noun and any prefix.
    (
        "h3-queue",
        [("count", "a queue two dogs long"), ("entity", "a brown animal")],
        {1: "animal"},
    ),
    ("h3-stack", [("count", "a stack two cups high"), ("entity", "a mug")], {1: "mug"}),
    ("h3-dice-wide", [("entity", "a die"), ("count", "There are two dice wide")], {0: "die"}),
    (
        "h3-number-of",
        [("entity", "a die"), ("count", "The number of dice is two feet wide")],
        {0: "die"},
    ),
    (
        "h3-dice-number",
        [("entity", "a die"), ("count", "The dice number two feet wide")],
        {0: "die"},
    ),
    (
        "h3-meter-sticks",
        [("entity", "a die"), ("count", "There are exactly two meter sticks long")],
        {0: "die"},
    ),
    *(
        (
            f"h3-{lead}-{other}-{adjective}",
            [
                ("entity", f"a {target}"),
                ("count", f"The {lead} of {other} is two feet {adjective}"),
            ],
            {0: target},
        )
        for target, other in (("die", "dice"), ("child", "children"), ("cup", "people"))
        for lead in ("number", "count", "total")
        for adjective in ("tall", "wide", "old")
    ),
    (
        "h3-two-measures",
        [
            ("count", "The house is two stories tall and three stories wide"),
            ("entity", "a balcony"),
        ],
        {1: "balcony"},
    ),
    # H4: an obfuscated quantity or noun in an outside text, before any classification.
    *(
        (f"h4-{name}", [("entity", text), ("entity", "a brown animal")], {1: "animal"})
        for name, text in (
            ("cyrillic-o", "tw\u043e dogs"),
            ("zero-width-space", "tw\u200bo dogs"),
            ("soft-hyphen", "sev\u00aderal dogs are brown"),
            ("zero-width-joiner", "a bro\u200dwn dog"),
            ("fullwidth", "\uff54\uff57\uff4f dogs"),
            ("comma", "a dog, a cat"),
            ("hyphen", "a gray-brown dog"),
            ("apostrophe", "the dog's bowl"),
        )
    ),
    # H5: an owner written after the noun, with the only guard being the closed grammar.
    *(
        (f"h5-{name}", [("count", "two cups"), ("attribute", text)], {0: "cup", 1: "cup"})
        for name, text in (
            ("is-hers", "the cup is hers"),
            ("and-mine", "a red cup and mine"),
            ("with-her-name", "a cup with her name"),
            ("owned-by", "the cup is owned by Alice"),
            ("is-mine", "the cup is mine"),
            ("is-own", "the cup is own"),
            ("belongs-to", "the cup belongs to him"),
        )
    ),
]


@pytest.mark.parametrize(
    "items,targets", [pytest.param(items, targets, id=name) for name, items, targets in _H_ROWS]
)
def test_c2r4_every_review_reproduction_refuses_end_to_end(
    items: list[tuple[str, str]], targets: dict[int, str]
) -> None:
    plan, outcome, authorized = _c2r_run(items, targets)
    assert not authorized
    assert not plan.groups and plan.failures
    assert not outcome.accepted()


def test_c2r4_the_tracked_table_covers_every_review_class() -> None:
    names = [name for name, _, _ in _H_ROWS]
    assert len(names) == len(set(names))
    for prefix in ("h1-", "h3-", "h4-", "h5-"):
        assert sum(name.startswith(prefix) for name in names) >= 7
    # Every reproduction row of the review tables is present by its text.
    texts = {text for _, items, _ in _H_ROWS for _, text in items}
    for expected in (
        "a stack of cups",
        "a drawing of a cup",
        "the handle of the cup is blue",
        "the cup is owned by Alice",
        "a cup and a cup",
        "a queue two dogs long",
        "tw\u043e dogs",
        "the cup is hers",
        "a red cup and mine",
        "a cup with her name",
    ):
        assert expected in texts


@pytest.mark.parametrize(
    "items",
    [
        [("entity", "a coherent cup"), ("entity", "a intact cup")],
        [("attribute", "the coherent cup is coherent"), ("attribute", "the intact cup is intact")],
        [("count", "two cups"), ("entity", "a coherent cup")],
    ],
)
def test_c2r4_two_source_noun_phrases_refuse_as_an_ambiguous_target(
    items: list[tuple[str, str]],
) -> None:
    plan, _, authorized = _c2r_run(items, {0: "cup", 1: "cup"})
    assert not authorized
    assert dict(plan.failures) == dict.fromkeys((0, 1), PlacementCode.TARGET_AMBIGUOUS)


_H_BASES: list[
    tuple[list[tuple[str, str]], dict[int, str], int, PlacementLimits, tuple[int, ...]]
] = [
    ([("entity", "a cup")], {0: "cup"}, 1, LIMITS, (0,)),
    (
        [("attribute", "the cup is coherent"), ("count", "two cups")],
        {0: "cup", 1: "cup"},
        2,
        LIMITS,
        (0, 1),
    ),
    (
        [
            ("count", "The lakeside house remains two stories tall."),
            ("entity", "The house has a coherent balcony."),
        ],
        {1: "balcony"},
        1,
        LIMITS,
        (0, 1),
    ),
    (
        [
            ("count", "Exactly three children are present."),
            ("event", "The three children are playing together."),
            ("attribute", "Children are coherent."),
        ],
        {0: "children", 1: "the children", 2: "Children"},
        3,
        LIMITS,
        (0, 1, 2),
    ),
]
_H_POSITIVES: list[tuple[list[tuple[str, str]], dict[int, str], int]] = [
    ([("entity", "There is a cup.")], {0: "cup"}, 1),
    ([("entity", "The shelf has a lakeside cup")], {0: "cup"}, 1),
    ([("attribute", "a coherent cup is intact")], {0: "cup"}, 1),
    (
        [("attribute", "his cup is intact"), ("count", "his two cups")],
        {0: "his cup", 1: "his cup"},
        2,
    ),
    ([("event", "a cat is coherent")], {0: "cat"}, 1),
    ([("entity", "a coherent cup")], {0: "cup"}, 1),
    # Since C2R Attempt 5 a bare "a cup" beside "The Cup is coherent." is two frames and refuses
    # (``_F1_ROWS``); the same parse in two spellings and two kinds still merges.
    (
        [("entity", "a cup is coherent"), ("attribute", "The Cup is coherent.")],
        {0: "cup", 1: "the cup"},
        1,
    ),
    *(
        (
            [("count", text), ("entity", "The house has a coherent balcony.")],
            {1: "balcony"},
            1,
        )
        for text in (
            "The lakeside house remains two stories tall.",
            "The tower stays three floors high",
            "The statue is two meters tall",
            "The wall is 12 feet long",
            "The tree is 3 years old",
            "The building remains two storeys high.",
        )
    ),
]


@pytest.mark.parametrize(
    "items,targets,total,limits,bound",
    [pytest.param(*row, id=f"base-{index}") for index, row in enumerate(_H_BASES)],
)
def test_c2r4_the_insertion_bases_authorize_their_trusted_total(
    items: list[tuple[str, str]],
    targets: dict[int, str],
    total: int,
    limits: PlacementLimits,
    bound: tuple[int, ...],
) -> None:
    assert _authorized_total(items, targets, limits) == total


@pytest.mark.parametrize(
    "items,targets,total",
    [pytest.param(*row, id=f"positive-{index}") for index, row in enumerate(_H_POSITIVES)],
)
def test_c2r4_controls_that_keep_authorizing(
    items: list[tuple[str, str]], targets: dict[int, str], total: int
) -> None:
    """Over-refusal guards: single-object shapes the closed grammar must still accept."""
    assert _authorized_total(items, targets) == total


_OWNER_WORD_LIST = [
    "his",
    "her",
    "their",
    "its",
    "my",
    "your",
    "our",
    "this",
    "that",
    "these",
    "those",
    "hers",
    "theirs",
    "mine",
    "yours",
    "ours",
    "thy",
    "thine",
    "whose",
    "own",
]


def test_c2r4_every_owner_word_is_outside_the_open_class() -> None:
    """The grammar's only owner position is a determiner, because no owner word is open-class."""
    for word in _OWNER_WORD_LIST:
        assert word in observation_module._NOMINAL_FUNCTION_WORDS, word
        assert not observation_module._open_class([word], 0), word


@pytest.mark.parametrize(
    "text,kind,nominal,expected",
    [
        ("a cup", "entity", ("cup",), (None, ("cup",))),
        ("The Cup.", "entity", ("cup",), (None, ("cup",))),
        ("cup is coherent", "attribute", ("cup",), (None, ("cup",))),
        ("his coherent cup is chipped", "attribute", ("cup",), ("his", ("coherent", "cup"))),
        ("these cups are coherent", "attribute", ("cups",), ("these", ("cups",))),
        ("there is a cup", "entity", ("cup",), (None, ("cup",))),
        ("there are cups", "entity", ("cups",), (None, ("cups",))),
        (
            "the house has a coherent balcony",
            "entity",
            ("balcony",),
            (None, ("coherent", "balcony")),
        ),
        ("the house have her balcony", "entity", ("balcony",), ("her", ("balcony",))),
        ("a cup on the table", "relation", ("cup",), (None, ("cup",))),
        ("the cup is next to the table", "relation", ("cup",), (None, ("cup",))),
        ("a cup on the table", "entity", ("cup",), None),
        ("a cup on the", "relation", ("cup",), None),
        ("a cup on the table near the lamp", "relation", ("cup",), None),
        ("a cup holder", "entity", ("cup",), None),
        ("a stack of cups", "entity", ("cup",), None),
        ("the cup is hers", "attribute", ("cup",), None),
        ("hers is a cup", "attribute", ("cup",), None),
        ("a cup is", "attribute", ("cup",), None),
        ("a cup is coherent tall", "attribute", ("cup",), None),
        ("there is no cup", "entity", ("cup",), None),
        ("there is there is a cup", "entity", ("cup",), None),
        ("the cup has a cup", "entity", ("cup",), None),
        ("a very big cup", "entity", ("cup",), None),
        ("a one cup", "entity", ("cup",), None),
        ("a b c d e cup", "entity", ("cup",), (None, ("b", "c", "d", "e", "cup"))),
        ("a b c d e f cup", "entity", ("cup",), None),
    ],
)
def test_c2r4_certify_subject_parses_the_whole_sentence_or_nothing(
    text: str,
    kind: str,
    nominal: tuple[str, ...],
    expected: tuple[str | None, tuple[str, ...]] | None,
) -> None:
    subject = observation_module._certify_subject(RequirementKind(kind), text, nominal)
    assert (None if subject is None else (subject.owner, subject.phrase)) == expected


_PLAIN_WORDS = (
    "stack", "handle", "drawing", "trio", "big", "tiny", "old", "wooden", "lots", "bunch",
    "group", "cat", "dog", "table", "ceramic", "empty", "painted", "broken", "sleeping",
)  # fmt: skip
_word = st.one_of(
    st.sampled_from(_PLAIN_WORDS),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8),
)


def _insert(text: str, position: int, addition: str) -> str:
    """Insert ``addition`` before the token at ``position`` (counted from the text start)."""
    period = text.endswith(".")
    tokens = text.removesuffix(".").split(" ")
    at = position % (len(tokens) + 1)
    tokens[at:at] = addition.split(" ")
    return " ".join(tokens) + ("." if period else "")


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    base=st.integers(0, len(_H_BASES) - 1),
    item=st.integers(0, 3),
    position=st.integers(0, 12),
    word=_word,
)
def test_c2r4_h1_an_inserted_open_class_word_never_authorizes_another_total(
    base: int, item: int, position: int, word: str
) -> None:
    """H1 property: a word added anywhere in an authorized plan never changes its total."""
    items, targets, total, limits, _ = _H_BASES[base]
    index = item % len(items)
    changed = list(items)
    changed[index] = (items[index][0], _insert(items[index][1], position, word))
    assert _authorized_total(changed, targets, limits) in (None, total)


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    base=st.integers(0, len(_H_BASES) - 1),
    item=st.integers(0, 3),
    position=st.integers(0, 12),
    head=_word,
)
def test_c2r4_h1_an_x_of_frame_in_a_bound_requirement_never_authorizes(
    base: int, item: int, position: int, head: str
) -> None:
    """H1 property: "<X> of" anywhere in a requirement the edit rests on refuses the plan."""
    items, targets, _, limits, bound = _H_BASES[base]
    index = bound[item % len(bound)]
    changed = list(items)
    changed[index] = (items[index][0], _insert(items[index][1], position, f"{head} of"))
    assert _authorized_total(changed, targets, limits) is None


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    first=st.sampled_from((None, *_COLOURS)),
    second=st.sampled_from((None, *_COLOURS)),
    spellings=st.tuples(st.integers(0, len(_SPELLINGS) - 1), st.integers(0, len(_SPELLINGS) - 1)),
    noun=st.sampled_from(_TARGETS),
)
def test_c2r4_h1_grouped_requirements_merge_only_when_their_noun_phrases_are_equal(
    first: str | None, second: str | None, spellings: tuple[int, int], noun: str
) -> None:
    def phrase(colour: str | None) -> str:
        return f"{colour} {noun}" if colour else noun

    # Both texts use the predicate frame with one adjective, so only the noun phrases differ
    # (the other slots are the C2R Attempt 5 merge property's).
    items = [
        ("entity", f"a {phrase(first)} is intact"),
        ("attribute", f"the {phrase(second)} is intact"),
    ]
    targets = {0: _SPELLINGS[spellings[0]](noun), 1: _SPELLINGS[spellings[1]](noun)}
    total = _authorized_total(items, targets)
    assert total == (1 if first == second else None)


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    noun=st.one_of(
        st.sampled_from([*_OUTSIDERS, "people", "cups", "meter sticks", "trees"]),
        st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8),
    ),
    copula=st.sampled_from(("is", "remains", "stays", "are")),
    adjective=st.sampled_from(("tall", "high", "wide", "long", "old", "deep")),
    cardinal=st.sampled_from(("two", "three", "2", "12")),
    lead=st.sampled_from(("The house", "A queue", "There", "The number of dice")),
)
def test_c2r4_h3_an_open_noun_never_takes_the_measure_exemption(
    noun: str, copula: str, adjective: str, cardinal: str, lead: str
) -> None:
    units = {
        "story", "stories", "storey", "storeys", "floor", "floors", "level", "levels", "meter",
        "meters", "metre", "metres", "foot", "feet", "inch", "inches", "centimeter",
        "centimeters", "centimetre", "centimetres", "year", "years",
    }  # fmt: skip
    text = f"{lead} {copula} {cardinal} {noun} {adjective}"
    items = [("count", text), ("entity", "The house has a coherent balcony.")]
    total = _authorized_total(items, {1: "balcony"})
    if noun in units and lead == "The house":
        assert total == 1
    elif noun not in units:
        assert total is None


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    character=st.characters(min_codepoint=0, max_codepoint=0x10FFFF),
    position=st.integers(0, 40),
    text=st.sampled_from(("a coherent animal", "the tree is lakeside", "a bench near water")),
)
def test_c2r4_h4_any_character_outside_the_closed_alphabet_in_an_outside_text_refuses(
    character: str, position: int, text: str
) -> None:
    """H4: I2 covers every ledger text, so a text the plan never names cannot hide a word."""
    index = position % (len(text) + 1)
    changed = text[:index] + character + text[index:]
    # An ASCII letter, digit or space, and a final period, are inside the closed alphabet.
    if (character.isascii() and (character.isalnum() or character == " ")) or (
        character == "." and index == len(text)
    ):
        return
    assert _authorized_total([("entity", "a table"), ("entity", changed)], {0: "table"}) is None
    # The clean text is the positive control: the refusal is the inserted character's.
    assert _authorized_total([("entity", "a table"), ("entity", text)], {0: "table"}) == 1


# C2R Attempt 5, F1 (Opus A4 review): grouping compared only the subject noun phrase, so two
# requirements that describe two objects merged under the model's one target. Every row
# names both requirements as one target; each must refuse as an ambiguous target.
_F1_ROWS: list[tuple[str, list[tuple[str, str]], dict[int, str]]] = [
    # The six review pairs (the first in both kinds).
    ("f1-a-cup-red-blue", [("attribute", "a cup is red"), ("attribute", "a cup is blue")], {}),
    ("f1-a-cup-red-blue-entity", [("entity", "a cup is red"), ("entity", "a cup is blue")], {}),
    (
        "f1-the-cup-red-blue",
        [("attribute", "the cup is red"), ("attribute", "the cup is blue")],
        {},
    ),
    (
        "f1-dog-brown-white",
        [("attribute", "a dog is brown"), ("attribute", "a dog is white")],
        {0: "dog", 1: "dog"},
    ),
    (
        "f1-table-shelf-has",
        [("entity", "the table has a cup"), ("entity", "the shelf has a cup")],
        {},
    ),
    ("f1-alice-bob-has", [("entity", "Alice has a cup"), ("entity", "Bob has a cup")], {}),
    (
        "f1-has-and-predicate",
        [("entity", "the table has a cup"), ("attribute", "a cup is red")],
        {},
    ),
    # Predicate siblings: event, tense, number and owner.
    (
        "f1-event-predicates",
        [("event", "a dog is small"), ("event", "a dog is large")],
        {0: "dog", 1: "dog"},
    ),
    ("f1-tense", [("attribute", "the cup was red"), ("attribute", "the cup is blue")], {}),
    ("f1-number", [("attribute", "the cups are red"), ("attribute", "the cup is blue")], {}),
    (
        "f1-owner-predicates",
        [("attribute", "his cup is red"), ("attribute", "his cup is blue")],
        {0: "his cup", 1: "his cup"},
    ),
    # Holder siblings: owner, modifier and number of the "has" holder.
    ("f1-holder-owner", [("entity", "his table has a cup"), ("entity", "her table has a cup")], {}),
    (
        "f1-holder-modifier",
        [("entity", "the wooden table has a cup"), ("entity", "the table has a cup")],
        {},
    ),
    (
        "f1-holder-number",
        [("entity", "the tables have a cup"), ("entity", "the table has a cup")],
        {},
    ),
    (
        "f1-holder-owner-owned-cup",
        [("entity", "her table has his cup"), ("entity", "his table has his cup")],
        {0: "his cup", 1: "his cup"},
    ),
    # Mixed frames: the slots cannot be compared one by one.
    ("f1-bare-and-predicate", [("entity", "a cup"), ("attribute", "a cup is red")], {}),
    ("f1-bare-and-has", [("entity", "a cup"), ("entity", "the table has a cup")], {}),
    (
        "f1-bare-and-relation",
        [("entity", "a cup"), ("relation", "a cup on the table"), ("entity", "a table")],
        {},
    ),
    (
        "f1-existence-and-predicate",
        [("entity", "there is a cup"), ("attribute", "the cup is red")],
        {},
    ),
    (
        "f1-relation-and-predicate",
        [("relation", "a cup on the table"), ("attribute", "a cup is red"), ("entity", "a table")],
        {},
    ),
    (
        "f1-relation-and-has",
        [("relation", "a cup on the table"), ("entity", "the table has a cup")],
        {},
    ),
    # Relation siblings: the anchor's owner and modifier, and the relation itself.
    (
        "f1-anchor-owner",
        [("relation", "a cup on his table"), ("relation", "a cup on her table")],
        {},
    ),
    (
        "f1-anchor-modifier",
        [("relation", "a cup on the wooden table"), ("relation", "a cup on the table")],
        {},
    ),
    (
        "f1-relation-phrase",
        [("relation", "a cup on the table"), ("relation", "a cup next to the table")],
        {},
    ),
    # Location tail of a count: a located count totals that place only.
    (
        "f1-count-two-places",
        [
            ("count", "two cups on the table"),
            ("count", "two cups on the shelf"),
            ("entity", "a table"),
            ("entity", "a shelf"),
        ],
        {},
    ),
    (
        "f1-located-count-and-predicate",
        [("count", "two cups on the table"), ("attribute", "a cup is red"), ("entity", "a table")],
        {},
    ),
    (
        "f1-outside-located-count-and-predicate",
        [("count", "two cups on the table"), ("attribute", "a cup is red"), ("entity", "a table")],
        {1: "cup"},
    ),
    (
        "f1-located-count-and-other-place",
        [
            ("count", "two cups on the table"),
            ("relation", "cups on the shelf"),
            ("entity", "a table"),
            ("entity", "a shelf"),
        ],
        {},
    ),
    (
        "f1-placeless-and-located-count",
        [("count", "two cups"), ("count", "two cups on the table"), ("entity", "a table")],
        {},
    ),
    (
        "f1-count-and-two-predicates",
        [("count", "two cups"), ("attribute", "a cup is red"), ("attribute", "a cup is blue")],
        {0: "cup", 1: "cup", 2: "cup"},
    ),
]


def _f1_targets(items: list[tuple[str, str]], targets: dict[int, str]) -> dict[int, str]:
    """The explicit targets, or ``cup`` for every requirement that is not context."""
    if targets:
        return targets
    return {i: "cup" for i, (_, text) in enumerate(items) if "cup" in text}


# Original F1 inputs remain verbatim. These rows now refuse earlier at the modifier
# gate; additional certified-word variants below still reach the A5 identity gate.
_N8_F1_MODIFIER_REFUSALS = frozenset(
    {
        "f1-a-cup-red-blue",
        "f1-a-cup-red-blue-entity",
        "f1-the-cup-red-blue",
        "f1-dog-brown-white",
        "f1-has-and-predicate",
        "f1-event-predicates",
        "f1-tense",
        "f1-number",
        "f1-owner-predicates",
        "f1-holder-modifier",
        "f1-bare-and-predicate",
        "f1-existence-and-predicate",
        "f1-relation-and-predicate",
        "f1-anchor-modifier",
        "f1-located-count-and-predicate",
        "f1-outside-located-count-and-predicate",
        "f1-count-and-two-predicates",
    }
)
_N8_F1_REPLACEMENTS = {
    "red": "coherent",
    "blue": "intact",
    "brown": "coherent",
    "white": "intact",
    "small": "coherent",
    "large": "intact",
    "wooden": "lakeside",
}
_N8_F1_SAFE_ROWS = [
    (
        name,
        [
            (
                kind,
                re.sub(
                    r"\b(" + "|".join(_N8_F1_REPLACEMENTS) + r")\b",
                    lambda match: _N8_F1_REPLACEMENTS[match[0]],
                    text,
                ),
            )
            for kind, text in items
        ],
        targets,
    )
    for name, items, targets in _F1_ROWS
    if name in _N8_F1_MODIFIER_REFUSALS
]
_N8_F1_CASES = [
    pytest.param(
        items,
        targets,
        PlacementCode.MODIFIER_UNCERTIFIED
        if name in _N8_F1_MODIFIER_REFUSALS
        else PlacementCode.TARGET_AMBIGUOUS,
        id=name,
    )
    for name, items, targets in _F1_ROWS
] + [
    pytest.param(items, targets, PlacementCode.TARGET_AMBIGUOUS, id="safe-" + name)
    for name, items, targets in _N8_F1_SAFE_ROWS
]


@pytest.mark.parametrize("items,targets,expected", _N8_F1_CASES)
def test_c2r5_f1_two_described_objects_refuse_end_to_end(
    items: list[tuple[str, str]], targets: dict[int, str], expected: PlacementCode
) -> None:
    targets = _f1_targets(items, targets)
    plan, outcome, authorized = _c2r_run(items, targets)
    assert not authorized
    assert not plan.groups and not outcome.accepted()
    assert dict(plan.failures) == dict.fromkeys(targets, expected)


@pytest.mark.parametrize("items,targets,expected", _N8_F1_CASES)
def test_c2r5_a_caller_built_merged_group_is_refused_by_validation(
    items: list[tuple[str, str]], targets: dict[int, str], expected: PlacementCode
) -> None:
    """The rebinding in ``validate_placement`` applies the same whole-parse comparison."""
    targets = _f1_targets(items, targets)
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=64)
    indices = tuple(targets)
    forged = PlacementGroup(
        slot=0,
        target=targets[indices[0]],
        indices=indices,
        keep_indices=tuple(i for i in range(len(items)) if i not in targets),
        forbidden_indices=(),
        required_total=1,
    )
    reply = parse_placement_reply(
        ledger, forged, LIMITS, _pair_reply(ledger, forged, PAIR_BOXES[0][:1])
    )
    decision = validate_placement(ledger, forged, reply, LIMITS)
    assert decision.code is expected


def test_c2r5_the_f1_table_covers_the_review_pairs_and_every_sibling_class() -> None:
    names = [name for name, _, _ in _F1_ROWS]
    assert len(names) == len(set(names))
    pairs = {tuple(text for _, text in items[:2]) for _, items, _ in _F1_ROWS}
    for pair in (
        ("a cup is red", "a cup is blue"),
        ("the cup is red", "the cup is blue"),
        ("a dog is brown", "a dog is white"),
        ("the table has a cup", "the shelf has a cup"),
        ("Alice has a cup", "Bob has a cup"),
        ("the table has a cup", "a cup is red"),
    ):
        assert pair in pairs
    for sibling in ("owner", "holder", "bare-and", "relation-and", "anchor", "count"):
        assert any(sibling in name for name in names), sibling


# One parse in two spellings (article, copula tense, "on top of"), or a placeless count with
# the sentences that describe its members, keeps one group: these guard over-refusal.
_F1_MERGES: list[tuple[list[tuple[str, str]], dict[int, str], int, str | None]] = [
    (
        [("attribute", "a cup is coherent"), ("attribute", "the cup was coherent")],
        {0: "cup", 1: "cup"},
        1,
        None,
    ),
    (
        [("entity", "the table has a cup"), ("entity", "a table has the cup")],
        {0: "cup", 1: "the cup"},
        1,
        None,
    ),
    (
        [("entity", "There is a coherent cup."), ("attribute", "the coherent cup")],
        {0: "cup", 1: "cup"},
        1,
        None,
    ),
    ([("count", "two cups"), ("entity", "the table has a cup")], {0: "cup", 1: "cup"}, 2, None),
    ([("count", "two cups"), ("attribute", "a cup is coherent")], {0: "cup", 1: "cup"}, 2, None),
    (
        [
            ("count", "two cups on the table"),
            ("relation", "cups on the table"),
            ("entity", "a table"),
        ],
        {0: "cup", 1: "cup"},
        2,
        "on",
    ),
    (
        [
            ("relation", "a cup on the table"),
            ("relation", "the cup is on top of the table"),
            ("entity", "a table"),
        ],
        {0: "cup", 1: "cup"},
        1,
        "on",
    ),
    (
        [
            ("count", "two cups on the table"),
            ("count", "the two cups on the table"),
            ("entity", "a table"),
        ],
        {0: "cup", 1: "cup"},
        2,
        None,
    ),
]


@pytest.mark.parametrize(
    "items,targets,total,relation",
    [pytest.param(*row, id=f"merge-{index}") for index, row in enumerate(_F1_MERGES)],
)
def test_c2r5_one_parse_in_two_spellings_keeps_one_group(
    items: list[tuple[str, str]], targets: dict[int, str], total: int, relation: str | None
) -> None:
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=64)
    answers = verdicts(*(MISSING if i in targets else SAT for i in range(len(items))))
    plan = placement_groups(
        ledger=ledger,
        verdicts=answers,
        proposals={i: add(target) for i, target in targets.items()},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.failures
    (group,) = plan.groups
    assert group.indices == tuple(targets) and group.required_total == total
    assert group.relation == relation
    if relation is None:
        # Without a relation the reply needs no anchor, so the whole chain authorizes.
        assert _authorized_total(items, targets) == total


@pytest.mark.parametrize(
    "text,kind,nominal,slots",
    [
        ("a cup", "entity", ("cup",), ("noun", None, None)),
        ("There is the cup.", "entity", ("cup",), ("noun", None, None)),
        ("the cup was coherent", "attribute", ("cup",), ("predicate", "coherent", None)),
        ("a dog is sleeping", "event", ("dog",), ("predicate", "sleeping", None)),
        ("the table has a cup", "entity", ("cup",), ("has", None, ("has", ("table",)))),
        ("his table have a cup", "entity", ("cup",), ("has", None, ("has", ("his", "table")))),
        ("Alice has a cup", "entity", ("cup",), ("has", None, ("has", ("alice",)))),
        ("a cup on the table", "relation", ("cup",), ("relation", None, ("on", ("table",)))),
        (
            "the cup is on top of his table",
            "relation",
            ("cup",),
            ("relation", None, ("on", ("his", "table"))),
        ),
        ("a cup next to a lamp", "relation", ("cup",), ("relation", None, ("next to", ("lamp",)))),
        ("a cup behind the lamp", "relation", ("cup",), ("relation", None, ("behind", ("lamp",)))),
    ],
)
def test_c2r5_certify_subject_keeps_every_identity_slot(
    text: str, kind: str, nominal: tuple[str, ...], slots: tuple[str, str | None, Any]
) -> None:
    subject = observation_module._certify_subject(RequirementKind(kind), text, nominal)
    assert subject is not None and subject.slots() == slots


def test_c2r5_a_count_reports_its_location_entity() -> None:
    names = ("a intact table",)
    assert observation_module._count_phrase("two cups on the intact table", names) == (
        2,
        ("cups",),
        ("intact", "table"),
    )
    assert observation_module._count_phrase("Exactly three children are present.") == (
        3,
        ("children",),
        (),
    )


# Merge property: the sentence shapes, slots and fillers are drawn by the test, and the oracle
# is the generator's own record of which object each text describes, not the parser.
_F1_NOUNS = ("cup", "plate", "bench", "lamp", "bowl", "vase")
_F1_PLURALS = {"bench": "benches"}
_F1_OWNERS = (None, "his", "her")
# Pools are disjoint: a predicate that repeats a word of the target's noun phrase is a second
# mention of the target, which the grammar refuses for another reason.
_F1_MODIFIERS = (None, "lakeside")
_F1_COUNT_LEADS = ("", "exactly", "there are", "has", "have", "with", "is", "are")
_F1_HOLDER_LEADS = frozenset({"has", "have", "with", "is", "are"})
_F1_PREDICATES = ("coherent", "intact")
_F1_HOLDERS = ("table", "shelf", "alice", "bob")
_F1_PLACES = ("table", "shelf")
_F1_RELATIONS = (("on", "on"), ("on top of", "on"), ("next to", "next to"), ("in", "in"))
_f1_filler = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8)
_F1_SLOT_NAMES = frozenset(
    {
        "frame", "owner", "article", "modifier", "kind", "copula", "predicate", "holder_owner",
        "holder", "relation", "anchor_owner", "anchor", "cardinal", "location", "count_lead",
    }
)  # fmt: skip


@st.composite
def _f1_description(draw: Any) -> dict[str, Any]:
    frame = draw(st.sampled_from(("bare", "existence", "predicate", "has", "relation", "count")))
    return {
        "frame": frame,
        "owner": draw(st.sampled_from(_F1_OWNERS)),
        "article": draw(st.sampled_from(("a", "the"))),
        "modifier": draw(st.sampled_from(_F1_MODIFIERS)),
        "kind": draw(st.sampled_from(("entity", "attribute", "event"))),
        "copula": draw(st.sampled_from(("is", "was"))),
        "predicate": draw(st.one_of(st.sampled_from(_F1_PREDICATES), _f1_filler)),
        "holder_owner": draw(st.sampled_from(_F1_OWNERS)),
        "holder": draw(st.one_of(st.sampled_from(_F1_HOLDERS), _f1_filler)),
        "relation": draw(st.sampled_from(_F1_RELATIONS)),
        "anchor_owner": draw(st.sampled_from(_F1_OWNERS)),
        "anchor": draw(st.sampled_from(_F1_PLACES)),
        "cardinal": draw(st.sampled_from(("two", "three"))),
        "location": draw(st.sampled_from((None, *_F1_PLACES))),
        "count_lead": draw(st.sampled_from(_F1_COUNT_LEADS)),
    }


def _f1_render(d: dict[str, Any], noun: str) -> tuple[str, str]:
    """The (kind, text) of one generated description."""
    modifier = f"{d['modifier']} " if d["modifier"] else ""
    phrase = f"{d['owner'] or d['article']} {modifier}{noun}"
    if d["frame"] == "bare":
        return d["kind"], phrase
    if d["frame"] == "existence":
        return d["kind"], f"there is {phrase}"
    if d["frame"] == "predicate":
        return d["kind"], f"{phrase} {d['copula']} {d['predicate']}"
    if d["frame"] == "has":
        holder = d["holder"] if d["holder_owner"] is None else f"{d['holder_owner']} {d['holder']}"
        return d["kind"], f"{holder} has {phrase}"
    if d["frame"] == "relation":
        anchor = f"{d['anchor_owner'] or 'the'} {d['anchor']}"
        return "relation", f"{phrase} {d['relation'][0]} {anchor}"
    lead = " ".join(x for x in (d["count_lead"], d["owner"]) if x)
    lead = f"{lead} " if lead else ""
    plural = _F1_PLURALS.get(noun, f"{noun}s")
    location = f" on the {d['location']}" if d["location"] else ""
    return "count", f"{lead}{d['cardinal']} {modifier}{plural}{location}"


def _f1_same_object(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Whether the generator described one object: every identity slot is equal.

    An article, a copula's tense and "there is" carry no identity. A count totals its noun
    phrase (at its location, when it states one): a sentence beside a placeless count
    describes one of the counted objects, and beside a located count it must state that
    place as an "on" relation.
    """

    def slots(d: dict[str, Any]) -> tuple[Any, ...]:
        frame = "bare" if d["frame"] == "existence" else d["frame"]
        if frame == "predicate":
            return frame, d["predicate"]
        if frame == "has":
            return frame, d["holder_owner"], d["holder"]
        if frame == "relation":
            return frame, d["relation"][1], d["anchor_owner"], d["anchor"]
        return (frame,)

    def place(d: dict[str, Any]) -> tuple[str, str | None, str] | None:
        return (
            (d["relation"][1], d["anchor_owner"], d["anchor"]) if d["frame"] == "relation" else None
        )

    if (first["owner"], first["modifier"]) != (second["owner"], second["modifier"]):
        return False
    counts = [d for d in (first, second) if d["frame"] == "count"]
    if any(d["count_lead"] in _F1_HOLDER_LEADS or (d["count_lead"] and d["owner"]) for d in counts):
        return False
    if len(counts) == 2:
        return first["location"] == second["location"] and first["cardinal"] == second["cardinal"]
    if len(counts) == 1:
        (count,) = counts
        (other,) = [d for d in (first, second) if d["frame"] != "count"]
        return count["location"] is None or place(other) == ("on", None, count["location"])
    return slots(first) == slots(second)


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    first=_f1_description(),
    drawn=_f1_description(),
    shared=st.sets(st.sampled_from(sorted(_F1_SLOT_NAMES))),
    core=st.booleans(),
    noun=st.sampled_from(_F1_NOUNS),
    spelling=st.integers(0, 2),
)
def test_c2r5_two_requirements_merge_only_when_they_describe_one_object(
    first: dict[str, Any],
    drawn: dict[str, Any],
    shared: set[str],
    core: bool,
    noun: str,
    spelling: int,
) -> None:
    """F1 property: a group forms, or the edit authorizes, only for one described object.

    The second description copies a random subset of the first's slots (in half of the
    examples always the frame, owner and modifier), so near misses that differ in a single
    slot are common.
    """
    if core:
        shared = shared | {"frame", "owner", "modifier"}
    second = {name: first[name] if name in shared else value for name, value in drawn.items()}
    items = [_f1_render(first, noun), _f1_render(second, noun)]
    assume(items[0][1].casefold() != items[1][1].casefold())
    context = [("entity", f"a {place}") for place in _F1_PLACES]
    # The model names the first text's whole noun phrase (a count binds only that phrase).
    base = f"{first['modifier']} {noun}" if first["modifier"] else noun
    owner = first["owner"]
    target = f"{owner} {base}" if owner else (base, f"the {base}", base.upper())[spelling]
    targets = {0: target, 1: target}
    same = _f1_same_object(first, second)
    prompt = ", ".join(text for _, text in [*items, *context])
    try:
        ledger = make_ledger(prompt, [*items, *context], max_excerpt_units=64)
    except ValueError:
        return  # the ledger itself refused the text; nothing can authorize
    answers = verdicts(MISSING, MISSING, SAT, SAT)
    plan = placement_groups(
        ledger=ledger,
        verdicts=answers,
        proposals={0: add(target), 1: add(target)},
        policy=approved(),
        limits=LIMITS,
    )
    near = (first["frame"], first["owner"], first["modifier"]) == (
        second["frame"],
        second["owner"],
        second["modifier"],
    )
    event(f"same={same} near_miss={near and not same} group={bool(plan.groups)}")
    if plan.groups:
        assert same, (items, plan.groups)
    # Over-refusal guard: one described object spelled with pool words keeps its group.
    pooled = all(
        d["predicate"] in _F1_PREDICATES and d["holder"] in _F1_HOLDERS for d in (first, second)
    )
    assert plan.groups or not (same and pooled), (items, dict(plan.failures))
    if _authorizes([*items, *context], targets):
        assert same, items


# Attempt 6: the two nominal-identity classes from the A5 independent reviews.
_A6_LEADS = ("has", "have", "with", "is", "are")
_A6_SENTENCES = (
    ("entity", "the table has a cup"),
    ("entity", "Alice has a cup"),
    ("attribute", "a cup is coherent"),
    ("entity", "a cup"),
    ("entity", "there is a cup"),
)
_A6_HOLDER_ROWS = [
    ([("count", f"{lead} two cups"), sentence], {0: "cup", 1: "cup"} if grouped else {1: "cup"})
    for lead in _A6_LEADS
    for sentence in _A6_SENTENCES
    for grouped in (False, True)
] + [
    ([("count", f"{left} two cups"), ("count", f"{right} two cups")], {0: "cup", 1: "cup"})
    for left, right in (("has", "have"), ("with", "has"), ("is", "are"), ("are", "has"))
]
_A6_MODIFIER_PAIRS = (
    ("news", "new", "stand"),
    ("glasses", "glass", "case"),
    ("woods", "wood", "lamp"),
    ("arms", "arm", "rack"),
    ("goods", "good", "cart"),
    ("clothes", "cloth", "bag"),
)
_A6_FRAMES = ("bare", "existence", "predicate", "has", "relation", "count")


def _a6_modifier_items(
    left: str, right: str, head: str, frame: str
) -> tuple[list[tuple[str, str]], str]:
    """Independent surface fixtures; no product grammar is used as the oracle."""
    if frame == "count":
        return [("count", f"two {left} {head}s"), ("entity", f"a {right} {head}")], f"{left} {head}"
    kind, template = {
        "bare": ("entity", "a {}"),
        "existence": ("entity", "there is a {}"),
        "predicate": ("attribute", "a {} is coherent"),
        "has": ("entity", "the table has a {}"),
        "relation": ("relation", "a {} on the table"),
    }[frame]
    items = [(kind, template.format(f"{word} {head}")) for word in (left, right)]
    if frame == "relation":
        items.append(("entity", "a table"))
    return items, head


def _a6_refuses_merged_reply(
    items: list[tuple[str, str]], targets: dict[int, str], total: int
) -> None:
    """Run all six stages and reject a caller-built merged reply even after planning refusal."""
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=64)
    answers = verdicts(*(MISSING if i in targets else SAT for i in range(len(items))))
    proposals = {i: add(target) for i, target in targets.items()}
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=approved(), limits=LIMITS
    )
    assert not plan.groups and set(plan.failures) == set(targets)
    group = PlacementGroup(
        slot=0,
        target=next(iter(targets.values())),
        indices=tuple(targets),
        keep_indices=tuple(i for i in range(len(items)) if i not in targets),
        forbidden_indices=(),
        required_total=total,
    )
    raw = _pair_reply(ledger, group, _c2r_boxes(0, total))
    if group.keep_indices:
        raw["keep"] = {
            f"k{n}": {"item": items[i][1], "boxes": [[0, 800, 1000, 1000]]}
            for n, i in enumerate(group.keep_indices)
        }
    reply = parse_placement_reply(ledger, group, LIMITS, raw)
    decision = validate_placement(ledger, group, reply, LIMITS)
    assert decision.code is not None
    outcome = finalize_placements(plan, (decision,), LIMITS)
    checked = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
    )
    assert not outcome.accepted() and not checked.edits
    assert not reconcile_audit_plan(ledger, checked).edit_authorized


@pytest.mark.parametrize("items,targets", _A6_HOLDER_ROWS)
def test_c2r6_holder_lead_sweep_refuses_end_to_end(
    items: list[tuple[str, str]], targets: dict[int, str]
) -> None:
    assert len(_A6_HOLDER_ROWS) == 54
    _a6_refuses_merged_reply(items, targets, 2)


@pytest.mark.parametrize("lead", _A6_LEADS)
@pytest.mark.parametrize("targets", [{0: "cup"}, {1: "cup"}, {0: "cup", 1: "cup"}])
def test_c2r6_holder_lead_full_context_refuses(lead: str, targets: dict[int, str]) -> None:
    # Explicit shelf context plus another holder, count in/out of the proposed group.
    _a6_refuses_merged_reply(
        [("count", f"{lead} two cups"), ("entity", "the table has a cup"), ("entity", "the shelf")],
        targets,
        2,
    )
    # A whole count sentence must not bypass the fragment lead refusal either.
    _a6_refuses_merged_reply(
        [("count", f"the shelf {lead} two cups"), ("entity", "the table has a cup")],
        targets,
        2,
    )


@pytest.mark.parametrize("left,right,head", _A6_MODIFIER_PAIRS)
@pytest.mark.parametrize("frame", _A6_FRAMES)
def test_c2r6_modifier_siblings_refuse_end_to_end(
    left: str, right: str, head: str, frame: str
) -> None:
    items, target = _a6_modifier_items(left, right, head, frame)
    _a6_refuses_merged_reply(items, {0: target, 1: target}, 2 if frame == "count" else 1)


@pytest.mark.parametrize("left,right,head", _A6_MODIFIER_PAIRS)
def test_c2r6_modifier_target_and_count_binding(left: str, right: str, head: str) -> None:
    target = f"{left} {head}"
    _a6_refuses_merged_reply([("entity", f"a {right} {head}")], {0: target}, 1)
    _a6_refuses_merged_reply([("count", f"two {right} {head}s")], {0: target}, 2)
    assert trusted_count(f"two {right} {head}s", target) is None
    assert not observation_module._phrase_ends_with((right, head), target)
    assert not observation_module._is_head((right, head), (left, head))


@pytest.mark.parametrize("head,plural", [("stand", "stands"), ("child", "children")])
@pytest.mark.parametrize("modifier", ["lakeside", "coherent", "intact"])
def test_c2r6_only_head_number_and_article_case_normalize(
    head: str, plural: str, modifier: str
) -> None:
    assert trusted_count(f"Exactly two {modifier} {plural}", f"THE {modifier.upper()} {head}") == 2
    assert (
        _authorized_total(
            [("entity", f"a {modifier} {head}"), ("entity", f"The {modifier.upper()} {plural}")],
            {0: head, 1: head},
        )
        == 1
    )


@pytest.mark.parametrize("lead", ["", "exactly ", "there are "])
def test_c2r6_plain_count_with_one_holder_sentence_still_totals_two(lead: str) -> None:
    # N4: PM decision pending user review, explicitly retained by the A6 brief.
    assert (
        _authorized_total(
            [("count", f"{lead}two cups"), ("entity", "Alice has a cup")], {0: "cup", 1: "cup"}
        )
        == 2
    )


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    modifiers=st.tuples(
        st.sampled_from(tuple(word for pair in _A6_MODIFIER_PAIRS for word in pair[:2])),
        st.sampled_from(tuple(word for pair in _A6_MODIFIER_PAIRS for word in pair[:2])),
    ),
    head=st.sampled_from(("stand", "case", "lamp", "rack", "cart", "bag", "cup")),
    frame=st.sampled_from(_A6_FRAMES),
    style=st.integers(0, 2),
    reverse=st.booleans(),
)
def test_c2r6_modifiers_are_independent_of_head_property(
    modifiers: tuple[str, str], head: str, frame: str, style: int, reverse: bool
) -> None:
    left, right = modifiers
    assume(left != right)
    items, target = _a6_modifier_items(left, right, head, frame)
    if reverse:
        items[:2] = reversed(items[:2])
    items = [(kind, _c2r_style(text, style)) for kind, text in items]
    _a6_refuses_merged_reply(items, {0: target, 1: target}, 2 if frame == "count" else 1)


# Decision 137: the pre-mortem is tracked data, not the authorization oracle.
_N1_TABLE = json.loads((ROOT / "tests/fixtures/c2n1_modifiers.json").read_text(encoding="utf-8"))
# Independent reviewed spellings: this list must not be generated from runtime constants.
_N1_MEMBERS = {"integrity": ["coherent", "intact"], "location": ["lakeside"]}
_N1_ALLOWED = frozenset(word for words in _N1_MEMBERS.values() for word in words)


def _n1_new_boxes(total: int) -> list[list[int]]:
    """``total`` disjoint wire boxes, every coordinate inside 0..PLACEMENT_COORDINATE_SCALE.

    Up to four boxes keep the original strip (x = 100 + 250 * i, the last ends at 950). Up to
    MAX_ADDED_INSTANCES boxes tile an 8 x 8 grid of 105 x 80 boxes above the keep strip (each is
    large enough for the area bound of ``LIMITS``); a larger total, which the reply bounds refuse
    anyway, tiles a 25-column grid of 30 x 15 boxes, enough for the 999 boxes the wire carries.
    """

    if 200 + 250 * (total - 1) <= PLACEMENT_COORDINATE_SCALE:
        return [[100 + 250 * i, 500, 200 + 250 * i, 600] for i in range(total)]
    if total <= MAX_ADDED_INSTANCES:
        return [
            [col * 125 + 5, row * 100 + 5, col * 125 + 110, row * 100 + 85]
            for row, col in (divmod(i, 8) for i in range(total))
        ]
    return [
        [col * 40 + 5, row * 25 + 5, col * 40 + 35, row * 25 + 20]
        for row, col in (divmod(i, 25) for i in range(total))
    ]


def _n1_run(
    items: list[tuple[str, str]],
    targets: dict[int, str],
    *,
    fixture: dict[str, Any] | None = None,
    literal_observations: bool = False,
) -> dict[str, Any]:
    """Six real composition stages with synthetic observations/geometry and hostile rebind.

    Unlike the older generic runner this supplies a valid anchor for relation controls.
    A refusal still receives a caller-built group and a parsed reply, never a bypass.
    """
    prompt = ", ".join(text for _, text in items)
    ledger = make_ledger(prompt, items, max_excerpt_units=64)
    answers = verdicts(
        *(
            MISSING if i in targets else ABSENT if kind == "negative" else SAT
            for i, (kind, _) in enumerate(items)
        )
    )
    policy = approved()
    if fixture is not None:
        # Synthetic trusted replay of the complete fixture, including original source
        # spans/IDs and policy. No persisted or provider-produced evidence is rebound.
        prompt = fixture["prompt"]["original_prompt"]
        envelope = build_prompt_envelope(
            prompt_id="original_prompt",
            role=PromptRole.ORIGINAL,
            raw_content=prompt,
            declared_format=PromptFormat(fixture["prompt"]["declared_format"]),
        )
        payload = ledger.model_dump(mode="json")
        payload["original_prompt_sha256"] = envelope.sha256
        for requirement, expected in zip(
            payload["requirements"], fixture["requirements"], strict=True
        ):
            excerpt = expected["source_span"]
            start = prompt.index(excerpt)
            requirement.update(
                id=expected["requirement_id"], mandatory=expected["mandatory"], depends_on=[]
            )
            requirement["source"].update(
                prompt_sha256=envelope.sha256,
                locator=f"chars:{start}:{start + len(excerpt)}",
                start=start,
                end=start + len(excerpt),
                excerpt=excerpt,
                excerpt_sha256=hashlib.sha256(excerpt.encode()).hexdigest(),
            )
        ledger = RequirementLedger.model_validate(payload)
        policy = CorrectionPolicy.model_validate(fixture["policy"])
        if literal_observations:
            answers = verdicts(
                *(
                    (
                        RequirementStatus(item["expected_status"]),
                        ObservationType(item["expected_observation"]),
                    )
                    for item in fixture["requirements"]
                )
            )
    proposals = {i: add(target) for i, target in targets.items()}
    limits = LIMITS
    plan = placement_groups(
        ledger=ledger, verdicts=answers, proposals=proposals, policy=policy, limits=limits
    )
    groups = plan.groups or (
        PlacementGroup(
            slot=0,
            target=next(iter(targets.values())),
            indices=tuple(targets),
            keep_indices=tuple(i for i in range(len(items)) if i not in targets),
            forbidden_indices=(),
            required_total=1,
        ),
    )
    decisions = []
    for group in groups:
        raw = _pair_reply(ledger, group, _n1_new_boxes(group.required_total))
        if group.forbidden_indices:
            raw["forbidden_conflict"] = "none"
        if group.relation:
            raw["anchor"] = {"name": group.anchor_name, "relation": group.relation, "box": TABLE}
        if group.keep_indices:
            raw["keep"] = {
                f"k{n}": {"item": items[i][1], "boxes": [[0, 800, 1000, 1000]]}
                for n, i in enumerate(group.keep_indices)
            }
        reply = parse_placement_reply(ledger, group, limits, raw)
        decisions.append(validate_placement(ledger, group, reply, limits))
    outcome = finalize_placements(plan, tuple(decisions), limits)
    checked = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=answers, proposals=proposals, placements=outcome
        ),
        prompt,
        policy,
    )
    authorized = reconcile_audit_plan(ledger, checked).edit_authorized
    return {
        "authorized": authorized,
        "total": sum(group.required_total for group in plan.groups) if authorized else None,
        "codes": list(outcome.review_reason_codes()),
        "planned": bool(plan.groups),
        "decision_codes": [
            decision.code.value if decision.code else None for decision in decisions
        ],
    }


@pytest.mark.parametrize("row", _N1_TABLE["attacks"], ids=lambda row: row["id"])
def test_c2n1_premortem_attack_table(row: dict[str, Any]) -> None:
    result = _n1_run(
        [tuple(item) for item in row["items"]],
        {int(i): target for i, target in row["targets"].items()},
    )
    assert not result["authorized"] and not result["planned"], result
    assert result["decision_codes"] and all(result["decision_codes"]), result


@pytest.mark.parametrize("row", _N1_TABLE["capabilities"], ids=lambda row: row["id"])
def test_c2n1_premortem_capability_table(row: dict[str, Any]) -> None:
    result = _n1_run(
        [tuple(item) for item in row["items"]],
        {int(i): target for i, target in row["targets"].items()},
    )
    expected = _N1_TABLE["attempt8_capability_totals"][row["id"]]
    assert result["total"] == expected, result
    assert result["authorized"] == (expected is not None), result


def test_c2n1_vocabulary_inventory() -> None:
    assert dict(observation_module._PLACEMENT_MODIFIER_CLASSES) == {
        key: frozenset(words) for key, words in _N1_MEMBERS.items()
    }
    assert len(_N1_TABLE["attacks"]) == 68 and len(_N1_TABLE["capabilities"]) == 18
    assert sum(map(len, _N1_MEMBERS.values())) == len(_N1_ALLOWED) == 3


_N1_SLOTS = (
    "nominal",
    "target",
    "predicate",
    "holder",
    "anchor",
    "count",
    "count_place",
    "measure",
    "outside",
)


def _n1_slot(
    word: str, slot: str, head: str = "cup"
) -> tuple[list[tuple[str, str]], dict[int, str]]:
    if slot == "nominal":
        return [("entity", f"a {word} {head}")], {0: head}
    if slot == "target":
        return [("entity", f"a {word} {head}")], {0: f"{word} {head}"}
    if slot == "predicate":
        return [("attribute", f"the {head} is {word}")], {0: head}
    if slot == "holder":
        return [("entity", f"the {word} table has a {head}")], {0: head}
    if slot == "anchor":
        return [("relation", f"a {head} is on the {word} table")], {0: head}
    if slot == "count":
        return [("count", f"two {word} {head}s")], {0: f"{word} {head}"}
    if slot == "count_place":
        return [("count", f"two {head}s on the {word} table"), ("entity", f"a {word} table")], {
            0: head
        }
    if slot == "measure":
        return [("entity", f"a {head}"), ("count", f"the {word} house remains two stories tall")], {
            0: head
        }
    assert slot == "outside"
    return [("entity", f"a {head}"), ("attribute", f"the {head} is {word}")], {0: head}


@pytest.mark.parametrize("word", sorted(_N1_ALLOWED))
@pytest.mark.parametrize("slot", _N1_SLOTS)
def test_c2n1_each_certified_member_authorizes(word: str, slot: str) -> None:
    items, targets = _n1_slot(word, slot)
    result = _n1_run(items, targets)
    assert result["total"] == (2 if slot in ("count", "count_place") else 1), result


@pytest.mark.parametrize(
    "word",
    [
        "missing",
        "absent",
        "stacked",
        "toy",
        "fictional",
        "news",
        "glasses",
        "redder",
        "reds",
        "woodens",
        "miniature",
        "standard",
    ],
)
@pytest.mark.parametrize("slot", _N1_SLOTS)
def test_c2n1_uncertified_sibling_slots(word: str, slot: str) -> None:
    result = _n1_run(*_n1_slot(word, slot))
    assert not result["authorized"] and not result["planned"], result
    assert result["codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result
    assert result["decision_codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result


# The random component is independent of the allowlist: do not filter it by runtime data.
_N1_WORDS = st.one_of(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=14),
    st.sampled_from(
        ("missing", "stacked", "toy", "empty", "red", "wooden", "coherent", "lakeside")
    ),
)


@example(word="hundred", slot="nominal", head="cup", upper=False)  # CI run 39941493894
@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    word=_N1_WORDS,
    slot=st.sampled_from(_N1_SLOTS),
    head=st.sampled_from(("cup", "lamp", "vase", "bowl")),
    upper=st.booleans(),
)
def test_c2n1_property_independent_modifier(word: str, slot: str, head: str, upper: bool) -> None:
    items, targets = _n1_slot(word, slot, head)
    if upper:
        items = [(kind, text.upper()) for kind, text in items]
        targets = {i: text.upper() for i, text in targets.items()}
    result = _n1_run(items, targets)
    event("certified" if word in _N1_ALLOWED else "uncertified")
    assert not result["authorized"] or word in _N1_ALLOWED, result


@pytest.mark.parametrize("total", [1, 3, 4, 5, 63, 64, 65, 100, 128, 129, 998, COUNT_GRAMMAR_MAX])
def test_c2n1_double_boxes_stay_on_the_wire(total: int) -> None:
    """CI run 39941493894: the old strip left the 0..1000 wire from the fifth box on."""
    boxes = _n1_new_boxes(total)
    assert len(boxes) == total
    assert all(
        0 <= x0 < x1 <= PLACEMENT_COORDINATE_SCALE and 0 <= y0 < y1 <= PLACEMENT_COORDINATE_SCALE
        for x0, y0, x1, y1 in boxes
    )
    assert len({tuple(box) for box in boxes}) == total


def _n1_count_outcome(count: int) -> tuple[bool, bool, str | None]:
    """Expected (authorized, planned, code) of a stated count of missing objects, no visible one.

    One reply carries at most MAX_ADDED_INSTANCES new boxes, so up to that many are placed. A
    larger count that still fits MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES is planned and
    refused by validate_placement as REPLY_BOUNDS (nothing is clamped); a count above that is
    refused when planning, as REPLY_BOUNDS up to COUNT_GRAMMAR_MAX and beyond the grammar after it.
    """
    if count <= MAX_ADDED_INSTANCES:
        return True, True, None
    if count <= MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES:
        return False, True, PlacementCode.REPLY_BOUNDS.value
    if count <= COUNT_GRAMMAR_MAX:
        return False, False, PlacementCode.REPLY_BOUNDS.value
    return False, False, PlacementCode.COUNT_BEYOND_GRAMMAR.value


@pytest.mark.parametrize("upper", [False, True])
@pytest.mark.parametrize(
    "phrase,count",
    [
        ("3", 3),
        ("4", 4),
        ("5", 5),
        ("63", 63),
        ("64", 64),
        ("65", 65),
        ("99", 99),
        ("100", 100),
        ("a hundred", 100),
        ("one hundred", 100),
        ("one hundred and one", 101),
        ("127", 127),
        ("128", 128),
        ("129", 129),
        ("nine hundred ninety nine", 999),
        ("999", 999),
        ("1000", 1000),
        ("a thousand", 1000),
        ("1001", 1001),
    ],
)
@pytest.mark.parametrize("form", ["plural", "bare_singular"])
def test_c2n1_large_counts_are_placed_or_refused_by_name(
    phrase: str, count: int, form: str, upper: bool
) -> None:
    """Sibling forms of the CI failure: the count word never reaches a malformed reply."""
    kind, text = ("count", f"{phrase} cups") if form == "plural" else ("entity", f"{phrase} cup")
    if upper:
        text = text.upper()
    authorized, planned, code = _n1_count_outcome(count)
    result = _n1_run([(kind, text)], {0: "CUP" if upper else "cup"})
    assert result["authorized"] is authorized, result
    assert result["planned"] is planned, result
    assert result["decision_codes"] == [code], result
    if authorized:
        assert result["total"] == count, result


def test_c2n1_count_of_one_hundred_is_refused_as_reply_bounds() -> None:
    """The falsifying example of CI run 39941493894, "a hundred cup", with its limit.

    A hundred objects to add exceed MAX_ADDED_INSTANCES (64 new boxes in one reply) while fitting
    the planning room of 128, so the group is planned and the reply is refused as REPLY_BOUNDS.
    """
    assert MAX_ADDED_INSTANCES == 64 and MAX_EXISTING_INSTANCES == 64
    result = _n1_run(*_n1_slot("hundred", "nominal", "cup"))
    assert _n1_count_outcome(100) == (False, True, PlacementCode.REPLY_BOUNDS.value)
    assert not result["authorized"] and result["planned"], result
    assert result["decision_codes"] == [PlacementCode.REPLY_BOUNDS.value], result
    assert result["codes"] == [PlacementCode.REPLY_BOUNDS.value], result


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    word=_N1_WORDS,
    slot=st.sampled_from(_N1_SLOTS),
    position=st.integers(0, 1),
    head=st.sampled_from(("cup", "lamp", "vase", "bowl")),
)
def test_c2n1_property_insertion_never_widens(
    word: str, slot: str, position: int, head: str
) -> None:
    assume(word not in _N1_ALLOWED)
    base_items, base_targets = _n1_slot("coherent", slot, head)
    base = _n1_run(base_items, base_targets)
    assert base["authorized"], base
    phrase = f"{word} coherent" if position == 0 else f"coherent {word}"
    items, targets = _n1_slot(phrase, slot, head)
    result = _n1_run(items, targets)
    assert not result["authorized"] and not result["planned"], result


@pytest.mark.parametrize(
    "items,targets",
    [
        ([("attribute", "a red cup is chipped")], {0: "cup"}),
        (
            [("attribute", "his cup is chipped"), ("count", "his two cups")],
            {0: "his cup", 1: "his cup"},
        ),
        ([("event", "a cat is sleeping")], {0: "cat"}),
        (
            [
                ("count", "Exactly three children are present."),
                ("event", "The three children are playing together."),
                ("attribute", "Children are smiling."),
            ],
            {0: "children", 1: "children", 2: "children"},
        ),
        *[
            (
                [("entity", f"a {word} stand"), ("entity", f"The {word.upper()} stands")],
                {0: "stand", 1: "stand"},
            )
            for word in ("news", "glasses")
        ],
    ],
)
def test_c2n1_previous_open_vocabulary_capabilities_now_review(
    items: list[tuple[str, str]], targets: dict[int, str]
) -> None:
    result = _n1_run(items, targets)
    assert not result["authorized"] and not result["planned"], result
    assert PlacementCode.MODIFIER_UNCERTIFIED.value in result["codes"], result


@pytest.mark.parametrize("word", ["COHERENT", "CoHeReNt", "INTACT", "LaKeSiDe"])
@pytest.mark.parametrize("article", ["a", "an", "the"])
def test_c2n1_existing_case_article_normalization(word: str, article: str) -> None:
    assert (
        _n1_run([("entity", f"{article} {word} cup")], {0: f"{article} {word} cup"})["total"] == 1
    )


@pytest.mark.parametrize(
    "text",
    [
        "a \uff52\uff45\uff44 cup",
        "a r\u0435d cup",
        "a red-cup",
        "a red\tcup",
        "a red\u200bcup",
        "a red  cup",
    ],
)
def test_c2n1_closed_alphabet_is_not_relaxed(text: str) -> None:
    assert not _n1_run([("entity", text)], {0: "cup"})["authorized"]


@pytest.mark.parametrize("case_id,total", [("C02", 1), ("C05", 3)])
@pytest.mark.parametrize("literal", [False, True])
def test_c2n1_full_fixture_ledger_and_policy(case_id: str, total: int, literal: bool) -> None:
    suite = yaml.safe_load(
        (ROOT / "configs/evaluation/sprint4-cases.yaml").read_text(encoding="utf-8")
    )
    case = next(item for item in suite["cases"] if item["case_id"] == case_id)
    items = [(item["kind"], item["text"]) for item in case["requirements"]]
    targets = {0: "balcony"} if case_id == "C02" else {0: "children", 1: "children"}
    result = _n1_run(items, targets, fixture=case, literal_observations=literal)
    assert result["total"] == (None if case_id == "C05" and literal else total), result
    assert result["authorized"] == (case_id != "C05" or not literal), result


@pytest.mark.parametrize("slot", _N1_SLOTS)
@pytest.mark.parametrize("phrase", ["coherent missing", "missing coherent"])
def test_c2n1_every_modifier_must_be_certified(slot: str, phrase: str) -> None:
    result = _n1_run(*_n1_slot(phrase, slot))
    assert not result["authorized"] and not result["planned"], result


@pytest.mark.parametrize(
    "word", ["antique", "left", "right", "sleeping", "running", "smiling", "chipped"]
)
@pytest.mark.parametrize("slot", ["nominal", "predicate", "anchor"])
def test_c2n1_displaced_legacy_vocabulary(word: str, slot: str) -> None:
    result = _n1_run(*_n1_slot(word, slot))
    assert not result["authorized"] and not result["planned"], result
    assert result["codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result


@pytest.mark.parametrize("row", _N1_TABLE["head_dependent_refusals"], ids=lambda row: row["id"])
def test_c2n1_head_dependent_refusal_table(row: dict[str, Any]) -> None:
    """Sol's exact 14 rows and sibling kinds refuse planning and hostile rebinding."""
    result = _n1_run(
        [tuple(item) for item in row["items"]],
        {int(i): target for i, target in row["targets"].items()},
    )
    assert not result["authorized"] and not result["planned"], result
    assert result["codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result
    assert result["decision_codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result


@pytest.mark.parametrize("word", _N1_TABLE["attempt8_removed_members"])
@pytest.mark.parametrize("slot", _N1_SLOTS)
def test_c2n1_removed_member_refuses_every_slot(word: str, slot: str) -> None:
    result = _n1_run(*_n1_slot(word, slot))
    assert not result["authorized"] and not result["planned"], result
    assert result["codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result
    assert result["decision_codes"] == [PlacementCode.MODIFIER_UNCERTIFIED.value], result


_N8_HEADS = {
    "animate": ("lion", "cat", "bird"),
    "body_part": ("eye", "hand", "leg"),
    "artifact": ("cup", "chair", "tire"),
}


def _n8_head_slot(word: str, slot: str, head: str) -> tuple[list[tuple[str, str]], dict[int, str]]:
    """Vary the actual modified head, including anchor/holder/measure slots."""
    items, targets = _n1_slot(word, slot, head)
    if slot in {"holder", "anchor", "count_place", "measure"}:
        # Keep the placed head disjoint from every tested holder/anchor head.
        items, targets = _n1_slot(word, slot, "lamp")
        fixed_head = "house" if slot == "measure" else "table"
        items = [
            (kind, text.replace(f"{word} {fixed_head}", f"{word} {head}")) for kind, text in items
        ]
    return items, targets


@pytest.mark.parametrize("word", ["coherent", "intact", "lakeside"])
@pytest.mark.parametrize("slot", _N1_SLOTS)
def test_c2n1_head_independence_exhaustive(word: str, slot: str) -> None:
    """Finite invariant grid; semantic certification is reviewed separately in the task."""
    expected = 2 if slot in {"count", "count_place"} else 1
    for kind, heads in _N8_HEADS.items():
        for head in heads:
            result = _n1_run(*_n8_head_slot(word, slot, head))
            assert result["planned"] and result["authorized"], (word, slot, kind, head, result)
            assert result["total"] == expected, (word, slot, kind, head, result)


@settings(max_examples=300, database=None, deadline=None, derandomize=True)
@given(
    word=st.sampled_from(("coherent", "intact", "lakeside")),
    slot=st.sampled_from(_N1_SLOTS),
    upper=st.booleans(),
    article=st.sampled_from(("a", "the")),
)
def test_c2n1_property_head_independence(word: str, slot: str, upper: bool, article: str) -> None:
    """All mixed heads have the same positive authorization outcome for each draw."""
    totals = []
    for kind, heads in _N8_HEADS.items():
        for head in heads:
            items, targets = _n8_head_slot(word, slot, head)
            # Count-location context must have a distinct excerpt, not a duplicate
            # substring of the count: that is a ledger-coverage failure, not a head test.
            if slot != "count_place":
                items = [(k, text.replace("a ", f"{article} ")) for k, text in items]
            if upper:
                items = [(k, text.upper()) for k, text in items]
                targets = {i: text.upper() for i, text in targets.items()}
            result = _n1_run(items, targets)
            assert result["authorized"] and result["planned"], (kind, head, result)
            totals.append(result["total"])
    assert totals == [2 if slot in {"count", "count_place"} else 1] * 9


def test_configured_host_match_iou_decides_which_kept_object_is_the_host() -> None:
    case = _two_keep_case()
    # The anchor box overlaps the kept table box with IoU 0.909: a host at 0.9 only.
    reply = _two_keep_reply(
        anchor=table_anchor(box=[0, 450, 1000, 950]), new_boxes=[[400, 480, 500, 580]]
    )
    assert codes_for(*case, reply) == ()
    strict = replace(LIMITS, host_match_min_iou=0.95)
    assert codes_for(*case, reply, limits=strict) == (PlacementCode.TOUCHES_PROTECTED.value,)
