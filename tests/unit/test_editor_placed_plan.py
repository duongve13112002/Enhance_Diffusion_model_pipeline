"""R3-ADD-EDITOR-PLACED (decisions 289a, 291a): configuration, schema 0.6 plan and I1 authority.

Requirements: R-193..R-195 (automatic ADD), R-235, R-050 (no false pass), R-218 (route-bound
evidence). Pre-mortem rows (tasks/archive/closed-20261231/R3_ADD_EDITOR_PLACED_PREMORTEM_GEMINI.md)
are named per test. Every model reply here is a labelled CPU fixture; no provider is called.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import (
    EDITOR_PLACED_SCHEMA_VERSION,
    AuditPlan,
    AuditPlanValidationContext,
    PlacementPlanData,
    RegionKind,
)
from image_correction.config import (
    EditorPlacedSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.editor_placed_exterior import editor_placed_verification
from image_correction.observation_audit import ObservationAuditError, assemble_audit_plan
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedEditorPlacement,
    authority_authorizes_plan,
    editor_placement_authorizes_plan,
    placement_authorizes_plan,
    plan_sha256_of,
)
from image_correction.support_assembly import policy_sha256
from tests.support.vlm_backend_profiles import bind_role_to_cloud
from tests.unit.test_missing_object_placement import (
    ABSENT,
    CAT_PROMPT,
    MISSING,
    SAT,
    WRONG,
    add,
    approved,
    cat_case,
    make_ledger,
    verdicts,
)

ROOT = Path(__file__).resolve().parents[2]
# test-only: a deadline inside the candidate timeout of configs/dev.yaml (1400 s).
TIMEOUT = 30.0
# Artifact-bound: sha256 of the sorted compact model-facing AuditPlan schema at base
# e7567783; schema 0.6 is application-assembled, so the VLM-facing schema stays 0.5.
BASE_SCHEMA_SHA256 = "34fbb4471f77b74313d87fef1932135b748416da5993723e17f1db0b2cc58dad"


def dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def automatic_add(payload: dict[str, Any]) -> dict[str, Any]:
    return payload["correction"]["review"]["automatic_add"]


def editor_placed(payload: dict[str, Any], **block: Any) -> dict[str, Any]:
    automatic_add(payload)["placement_mode"] = "editor_placed"
    automatic_add(payload)["editor_placed"] = {
        "timeout_seconds": TIMEOUT,
        "pass_policy": "unverified",
        **block,
    }
    return payload


def resolved_from(payload: dict[str, Any]) -> ResolvedRuntimeSettings:
    return replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )


def test_defaults_are_declared_in_the_profile_dump() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert settings.correction is not None
    add_settings = settings.correction.review.automatic_add
    assert add_settings is not None
    assert add_settings.placement_mode == "boxes"
    # Decision 299c: dev maps its Qwen-Image-2.1 routes only; the ordered FLUX.2 route is
    # unmapped, so the deployment places by boxes and the pass policy stays the default.
    assert add_settings.editor_placed is not None
    assert add_settings.editor_placed.pass_policy == "unverified"
    assert not settings.correction.editor_placed_mode
    dumped = automatic_add(dev_payload())
    # R-255: the profile declares both keys, so the dump carries them.
    assert dumped["placement_mode"] == "boxes"
    assert dumped["editor_placed"]["pass_policy"] == "unverified"
    assert editor_placed_verification(settings, None) is None


@pytest.mark.parametrize("policy", ["unverified", "visual"])
def test_editor_placed_override_reaches_the_verification(policy: str) -> None:
    block = {"pass_policy": policy}
    settings = resolved_from(editor_placed(dev_payload(), **block)).settings
    dumped = automatic_add(settings.model_dump(mode="python"))
    assert dumped["placement_mode"] == "editor_placed"
    assert dumped["editor_placed"] == {"timeout_seconds": TIMEOUT, **block}
    verification = editor_placed_verification(settings, None)
    assert verification is not None
    assert verification.policy == policy
    assert verification.timeout_seconds == TIMEOUT
    assert verification.judge is None


def _refuse(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(payload)


def test_block_and_mode_are_required_together() -> None:
    # A block with neither the profile mode nor a route entry naming editor_placed.
    payload = dev_payload()
    automatic_add(payload)["placement_mode_by_route"] = {}
    _refuse(payload, "required exactly for placement_mode editor_placed")
    # A mode (profile or route entry) without the block.
    payload = dev_payload()
    automatic_add(payload)["placement_mode"] = "editor_placed"
    automatic_add(payload)["editor_placed"] = None
    _refuse(payload, "required exactly for placement_mode editor_placed")
    payload = dev_payload()
    automatic_add(payload)["editor_placed"] = None
    _refuse(payload, "required exactly for placement_mode editor_placed")


@pytest.mark.parametrize(
    ("change", "match"),
    [
        # Pre-mortem 7.1: a disabled ADD never runs in editor-placed mode.
        ({"enabled": False}, "requires enabled"),
        # Pre-mortem 7.2: a re-plan binds fresh boxes; there are none.
        ({"placement_fallback": "replan"}, "replan requires boxes"),
        # Pre-mortem 7.3: a mask-free later pass may redraw an earlier kind.
        ({"multi_kind_mode": "sequential"}, "requires multi_kind_mode one_pass"),
        ({"placement_mode": "anywhere"}, "placement_mode"),
    ],
)
def test_editor_placed_refuses_incompatible_add_settings(
    change: dict[str, Any], match: str
) -> None:
    payload = editor_placed(dev_payload())
    automatic_add(payload).update(change)
    _refuse(payload, match)


@pytest.mark.parametrize(
    ("block", "match"),
    [
        ({"timeout_seconds": 0.0}, "greater than 0"),
        ({"timeout_seconds": float("inf")}, "timeout_seconds"),
        ({"timeout_seconds": float("nan")}, "timeout_seconds"),
        ({"timeout_seconds": "30"}, "valid number"),
        ({"timeout_seconds": True}, "valid number"),
        # Decision 315: no source ceiling; the only upper bound is the candidate timeout.
        (
            {"timeout_seconds": 7_200.5, "pass_policy": "unverified"},
            "cannot exceed the candidate timeout",
        ),
        (
            {"timeout_seconds": 1_400.5, "pass_policy": "unverified"},
            "cannot exceed the candidate timeout",
        ),
        ({"timeout_seconds": TIMEOUT, "pass_policy": "trusted"}, "pass_policy"),
        ({"timeout_seconds": TIMEOUT, "exterior": "on"}, "Extra inputs"),
        ({}, "timeout_seconds"),
        ({"timeout_seconds": TIMEOUT}, "pass_policy"),
    ],
)
def test_editor_placed_block_is_validated(block: dict[str, Any], match: str) -> None:
    payload = editor_placed(dev_payload())
    automatic_add(payload)["editor_placed"] = block
    _refuse(payload, match)


def test_timeout_may_equal_the_candidate_timeout() -> None:
    payload = editor_placed(dev_payload())
    automatic_add(payload)["editor_placed"]["timeout_seconds"] = 1_400.0
    RuntimeSettings.model_validate(payload)


def test_a_deterministic_composite_chain_route_is_refused() -> None:
    # The SDXL route keeps a deterministic composite; it needs a support mask.
    payload = editor_placed(dev_payload())
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = ["sdxl-images-edit"]
    _refuse(payload, "cannot use a deterministic_composite route")
    # The same chain is admitted in the box mode (the refusal is mode-owned).
    payload = dev_payload()
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = ["sdxl-images-edit"]
    RuntimeSettings.model_validate(payload)


def test_editor_placed_requires_the_observation_first_audit() -> None:
    payload = editor_placed(dev_payload())
    payload["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    payload["placement_planning"]["enabled"] = False
    # Count removal has its own observation-first check; switch it off to reach this one.
    payload["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    _refuse(payload, "editor_placed requires the observation-first Qwen audit")


def test_the_claude_audit_provider_loads_with_editor_placed_add() -> None:
    # Decision 555: the audit is provider-neutral, so editor-placed ADD (one observation-first
    # audit, no placement call) runs on a Claude audit like on the local one.
    payload = editor_placed(dev_payload())
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["audit"]["enabled"] = True
    payload["requirement_planner"]["audit_provider_id"] = "claude"
    bind_role_to_cloud(payload, "audit")
    # The inherited boxes authority names Haiku, which now performs the placement audit itself.
    _refuse(
        payload, r"post_edit_verification lists the placement \(planner\) model claude-haiku-5-5"
    )
    automatic_add(payload)["post_edit_verification"].update(pass_policy="unverified", verifiers=[])
    settings = RuntimeSettings.model_validate(payload)
    assert settings.requirement_planner is not None
    assert settings.requirement_planner.audit_provider_id == "claude"
    assert settings.correction is not None and settings.correction.editor_placed_mode
    add = settings.correction.review.automatic_add
    assert add is not None and add.editor_placed is not None
    assert add.editor_placed.pass_policy == "unverified"
    assert add.post_edit_verification.pass_policy == "unverified"
    assert not add.post_edit_verification.verifiers


def test_the_claude_role_without_the_provider_is_refused_in_editor_placed_mode() -> None:
    payload = editor_placed(dev_payload())
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["audit"]["enabled"] = True
    _refuse(payload, "claude.roles.audit.enabled requires requirement_planner.audit_provider_id")


def test_editor_placed_settings_are_frozen_and_strict() -> None:
    settings = EditorPlacedSettings(timeout_seconds=TIMEOUT, pass_policy="unverified")
    assert settings.model_dump() == {"timeout_seconds": TIMEOUT, "pass_policy": "unverified"}
    with pytest.raises(ValidationError, match="pass_policy"):
        EditorPlacedSettings(timeout_seconds=TIMEOUT)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        settings.pass_policy = "visual"  # type: ignore[misc]


def cat_plan_payload(**overrides: Any) -> dict[str, Any]:
    ledger, observed, proposals = cat_case()
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=observed, proposals=proposals, editor_placed=True
    )
    payload.update(overrides)
    return payload


def context(permitted: bool = True, policy: CorrectionPolicy | None = None) -> Any:
    return AuditPlanValidationContext(
        original_prompt=CAT_PROMPT,
        policy=policy or approved(),
        editor_placed_permitted=permitted,
    )


def validate(payload: dict[str, Any], permitted: bool = True) -> AuditPlan:
    return AuditPlan.validate_payload(payload, context=context(permitted))


def test_assembly_builds_one_mask_free_add_on_schema_0_6() -> None:
    payload = cat_plan_payload()
    plan = validate(payload)
    assert plan.schema_version == EDITOR_PLACED_SCHEMA_VERSION
    assert [region.kind for region in plan.regions] == [RegionKind.EDITOR_PLACED]
    region = plan.regions[0]
    assert region.box_xyxy_norm is None and region.sam_text is None
    assert [edit.operation.value for edit in plan.edits] == ["add"]
    assert plan.edits[0].region_ids == (region.id,)
    assert plan.edits[0].reference_ids == ()


def test_assembly_refuses_box_placements_and_routes_other_edits_to_review() -> None:
    ledger, observed, proposals = cat_case()
    with pytest.raises(ObservationAuditError, match="no box placements"):
        assemble_audit_plan(
            ledger=ledger,
            verdicts=observed,
            proposals=proposals,
            placements=object(),  # type: ignore[arg-type]
            editor_placed=True,
        )
    # Pre-mortem 2.3: a violated non-ADD requirement never rides an editor-placed plan.
    mixed = verdicts(WRONG, SAT, MISSING, SAT)
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=mixed, proposals=proposals, editor_placed=True
    )
    assert payload["recommendation"] == "review"
    assert payload["schema_version"] == "0.5"
    assert payload["edits"] == [] and payload["regions"] == []


def test_one_object_named_twice_is_added_once() -> None:
    ledger = make_ledger(
        "a bench, a cat, the cat is asleep",
        [("entity", "a bench"), ("entity", "a cat"), ("attribute", "the cat is asleep")],
        participants={2: (1,)},
    )
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts(SAT, MISSING, MISSING),
        proposals={1: add("cat"), 2: add("cat", "Add a sleeping cat.")},
        editor_placed=True,
    )
    assert len(payload["edits"]) == 1
    assert len(payload["edits"][0]["requirement_ids"]) == 2


def test_schema_0_5_refuses_editor_placed_regions() -> None:
    payload = cat_plan_payload(schema_version="0.5")
    with pytest.raises(ValidationError, match=r"require schema 0\.6"):
        validate(payload)


def test_schema_0_6_requires_editor_placed_regions() -> None:
    ledger, _observed, _proposals = cat_case()
    payload = assemble_audit_plan(ledger=ledger, verdicts=verdicts(SAT, SAT, SAT, ABSENT))
    assert payload["recommendation"] == "unchanged"
    payload["schema_version"] = "0.6"
    with pytest.raises(ValidationError, match=r"schema 0\.6 requires editor_placed regions"):
        validate(payload)


def test_the_trusted_permission_is_required() -> None:
    # Pre-mortem 1.1: a model reply cannot grant itself the editor-placed mode.
    with pytest.raises(ValidationError, match="configured editor-placed mode"):
        validate(cat_plan_payload(), permitted=False)


def test_placement_plan_data_never_carries_editor_placed_regions() -> None:
    with pytest.raises(ValidationError, match="executable AuditPlan"):
        PlacementPlanData.validate_payload(cat_plan_payload(), context=context())


def _mutated(mutate: Any) -> dict[str, Any]:
    payload = cat_plan_payload()
    mutate(payload)
    return payload


def _with_global(payload: dict[str, Any]) -> None:
    payload["regions"].append(
        {
            "id": "region_global",
            "kind": "global",
            "target_entity_ids": [],
            "sam_text": None,
            "selection": None,
            "selector_box_xyxy_norm": None,
            "parent_region_id": None,
            "box_xyxy_norm": None,
            "purpose": "Whole image.",
        }
    )


def _second_edit_on_same_region(payload: dict[str, Any]) -> None:
    edit = copy.deepcopy(payload["edits"][0])
    edit["id"] = "edit_add_again"
    payload["edits"].append(edit)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        # Pre-mortem 2.1: never GLOBAL; ADD only; no references.
        (lambda p: p["edits"][0].update(operation="replace"), "only on ADD edits"),
        (_with_global, "carries only editor_placed regions|global"),
        (lambda p: p["edits"][0].update(reference_ids=["ref_x"]), "reference"),
        # Pre-mortem 2.2: box, SAM text, selector and parent fields are refused.
        (lambda p: p["regions"][0].update(box_xyxy_norm=[0.1, 0.1, 0.5, 0.5]), "forbid query"),
        (lambda p: p["regions"][0].update(selection="largest"), "forbid query|selection"),
        (lambda p: p["regions"][0].update(parent_region_id="region_x"), "forbid query|parent"),
        (lambda p: p["regions"][0].update(sam_text="cat"), "forbid query"),
        (lambda p: p["regions"][0].update(target_entity_ids=[]), "at least one target"),
        # Pre-mortem 2.4: the edit targets only absent entities, exactly its region's.
        (lambda p: p["entities"][0].update(visibility="visible"), "absent entities|visib"),
        (_second_edit_on_same_region, "exactly one edit"),
    ],
)
def test_the_editor_placed_allowlist_fails_closed(mutate: Any, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        validate(_mutated(mutate))


def test_model_facing_schema_is_byte_identical_to_the_base() -> None:
    schema = AuditPlan.model_json_schema()
    assert schema["properties"]["schema_version"]["const"] == "0.5"
    assert "editor_placed" not in schema["$defs"]["RegionKind"]["enum"]
    assert "count" not in schema["$defs"]["RegionSelection"]["enum"]
    assert "edit_job" not in schema["properties"]

    # Recover the base by undoing the approved target quote and typed-negative additions.
    region = schema["$defs"]["RegionProposal"]
    assert "selection_count" not in region["properties"]
    target_quotes = region["properties"].pop("target_quotes")
    assert "target_quotes" not in region["required"]
    assert target_quotes["default"] is None
    assert [branch["type"] for branch in target_quotes["anyOf"]] == ["array", "null"]
    # The v15 source-selector audit adds one optional normalized XYXY tuple (d339e7df).
    selector_box = region["properties"].pop("source_selector_box_xyxy_norm")
    assert "source_selector_box_xyxy_norm" not in region["required"]
    assert selector_box["default"] is None
    assert selector_box["anyOf"] == [
        {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "prefixItems": [{"type": "number"}] * 4,
        },
        {"type": "null"},
    ]
    for model, field, default, value_type in (
        ("RequirementSource", "start", None, "integer"),
        ("RequirementSource", "end", None, "integer"),
        ("Requirement", "negative_target", None, "string"),
        ("Requirement", "requested_edit", False, "boolean"),
    ):
        definition = schema["$defs"][model]
        assert field not in definition["required"]
        node = definition["properties"].pop(field)
        assert node["default"] is default
        if default is None:
            assert [branch["type"] for branch in node["anyOf"]] == [value_type, "null"]
        else:
            assert node["type"] == value_type
    encoded = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(encoded).hexdigest() == BASE_SCHEMA_SHA256


def test_permission_flag_is_left_out_of_the_context_dump() -> None:
    assert "editor_placed_permitted" not in context(False).model_dump()
    assert context(True).model_dump()["editor_placed_permitted"] is True


def authority(plan: AuditPlan, policy: CorrectionPolicy, **changes: Any) -> Any:
    now = datetime(2026, 10, 13, tzinfo=UTC)
    values: dict[str, Any] = {
        "job_id": "job_1",
        "actor_id": "actor_1",
        "config_sha256": "c" * 64,
        "policy_sha256": policy_sha256(policy),
        "plan_sha256": plan_sha256_of(plan),
        "edit_ids": frozenset(edit.id for edit in plan.edits),
        "region_ids": frozenset(region.id for region in plan.regions),
        "deadline_at": now + timedelta(hours=1),
        "evaluated_at": now,
        # test-only: the registry key stands in for ReviewedExecutionRegistry resolution.
        "_key": _PLACEMENT_RESOLUTION_KEY,
    }
    values.update(changes)
    return RegistryResolvedEditorPlacement(**values)


def test_i1_only_the_registry_resolves_the_editor_placed_authority() -> None:
    plan = validate(cat_plan_payload())
    policy = approved()
    with pytest.raises(TypeError, match="registry resolution"):
        authority(plan, policy, _key=object())
    resolved = authority(plan, policy)
    with pytest.raises(AttributeError):
        resolved.plan_sha256 = "0" * 64
    with pytest.raises(TypeError, match="not serializable"):
        copy.deepcopy(resolved)
    assert editor_placement_authorizes_plan(resolved, plan, policy)
    assert authority_authorizes_plan(resolved, plan, policy)
    # The box predicate never accepts the editor-placed authority.
    assert not placement_authorizes_plan(resolved, plan, policy)


def test_i1_the_authority_binds_the_exact_plan_and_policy() -> None:
    plan = validate(cat_plan_payload())
    policy = approved()
    resolved = authority(plan, policy)
    other = validate(cat_plan_payload(coverage_notes="Different plan bytes."))
    assert not editor_placement_authorizes_plan(resolved, other, policy)
    assert not editor_placement_authorizes_plan(
        resolved, plan, approved(preservation_mode="pixel_exact")
    )
    assert not editor_placement_authorizes_plan(object(), plan, policy)
    assert not editor_placement_authorizes_plan(
        authority(plan, policy, region_ids=frozenset({"region_other"})), plan, policy
    )
    assert not editor_placement_authorizes_plan(
        authority(plan, policy, edit_ids=frozenset()), plan, policy
    )
    with pytest.raises(ValueError, match="expired"):
        authority(plan, policy, deadline_at=datetime(2026, 10, 13, tzinfo=UTC))


@given(
    instruction=st.text(min_size=1, max_size=40).filter(lambda value: value.strip()),
    flip=st.integers(min_value=0, max_value=63),
)
def test_i1_any_plan_byte_change_revokes_the_authority(instruction: str, flip: int) -> None:
    plan = validate(cat_plan_payload())
    policy = approved()
    resolved = authority(plan, policy)
    payload = cat_plan_payload()
    payload["edits"][0]["change_instruction"] = instruction
    try:
        changed = validate(payload)
    except ValidationError:
        return
    if plan_sha256_of(changed) == plan_sha256_of(plan):
        assert changed == plan
        return
    assert not editor_placement_authorizes_plan(resolved, changed, policy)
    stale = authority(
        plan,
        policy,
        plan_sha256=plan_sha256_of(plan)[:flip] + "x" + plan_sha256_of(plan)[flip + 1 :],
    )
    assert not editor_placement_authorizes_plan(stale, plan, policy)
