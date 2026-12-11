"""Decision 943 (R-261, R-260): route ``prompt_only`` removes an attested prompt negative by ONE
maskless whole-image instruction edit.

Fail-closed allowlist invariant under test: a whole-image removal exists only for the exact
shape "global edit, change kind ``object_remove``, every bound requirement an attested,
unflagged, ``object_remove`` negative", only under the request policy's
``attested_global_removal`` flag (set from the profile route ``prompt_only``) AND a ceiling and
grants that list ``object_remove``. Every other row kind, operation, scope, kind and route keeps
its refusal; the ``sam_mask`` route and the edit flow are unchanged. The instruction comes from
the ledger's entity text, never from the model's reply, and no row text is matched.

Labelled doubles only: scripted local verdict transport; the audit prompt rendering, parsing,
assembly, authorisation, region approval, route eligibility and configuration are the real code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import EditOperationKind, RegionKind, RequirementKind
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecutionError,
    AuditInvocation,
)
from image_correction.change_kinds import (
    CHANGE_KIND_NOT_PERMITTED,
    ChangeKind,
    ChangeKindGate,
    ChangeScope,
    RequirementTag,
    authorize_change,
    grants_from_pairs,
    legacy_pairs,
)
from image_correction.config import RuntimeSettings, capacity_one_route_orderable
from image_correction.contracts import CorrectionPolicy
from image_correction.deterministic_composite import (
    CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY,
    EDITOR_PLACED_ROUTE_MASK_BOUND,
    PreservationStrategyName,
    RouteFacts,
    first_eligible_route_index,
    route_ineligibility,
)
from image_correction.global_edits import (
    approved_global_regions,
    attested_global_removal_edit,
    plan_has_global_removal,
)
from image_correction.observation_audit import (
    ATTESTED_GLOBAL_REMOVAL_EDIT_REVISION,
    ATTESTED_REMOVAL_EDIT_REVISION,
    apply_attested_violations,
    attested_removal_scopes,
    render_edit_prompt,
    violated_indices,
)
from tests.config_factories import change_kind_ceiling_payload
from tests.integration.test_qwen_audit_service import request_and_source
from tests.unit.test_attested_violations import (
    NO_REMOVE,
    REMOVE_ONLY,
    _verdict_reply,
    fact,
    hat_ledger,
    local_reading,
    source,
)
from tests.unit.test_auto_bundle_outlives_job import _both_lifetimes, _payload, _required
from tests.unit.test_observation_audit import ScriptedTransport, _service, policy

T = ChangeScope.TARGET
W = ChangeScope.WHOLE_IMAGE
REMOVE = ChangeKind.OBJECT_REMOVE
# The deployment ceiling of a profile that opens the global edit permission (the A/B profile).
DEPLOYMENT_CEILING = grants_from_pairs(legacy_pairs(pose=False, layout=False, global_edit=True))


def removal_policy(**changes: Any) -> CorrectionPolicy:
    return policy(attested_global_removal=True, max_extra_vlm_calls=0, **changes)


def _invocation(
    root: Path,
    ledger: Any,
    prompt: str,
    *,
    facts: Any,
    route: Any = "prompt_only",
    ceiling: Any = None,
    request_policy: CorrectionPolicy | None = None,
) -> Any:
    request, image = request_and_source(root, "attested-global")
    request = request.model_copy(
        update={
            "original_prompt": prompt,
            "policy": removal_policy() if request_policy is None else request_policy,
        }
    )
    return AuditInvocation(
        request=request,
        source_image=image,
        change_kind_ceiling=DEPLOYMENT_CEILING if ceiling is None else ceiling,
        trusted_requirement_ledger=ledger,
        attested_violations=facts,
        attested_removal=route,
    )


def _whole_image_reply(carrier: str, instruction: str = "Remove the hat.") -> str:
    return json.dumps(
        {
            "r1": {
                "requirement": "without any hat (excluded: any hat)",
                "instruction": instruction,
                "action": "whole_image",
                "target": "hat",
                "target_requirement_id": carrier,
            }
        }
    )


def _plan(project_tmp: Path, **overrides: Any) -> tuple[Any, str, str, str]:
    prompt, ledger, negative, carrier = hat_ledger()
    transport = ScriptedTransport([_verdict_reply(ledger), _whole_image_reply(carrier)])
    execution = _service(project_tmp, transport, "observation_first_v1").audit(
        _invocation(project_tmp, ledger, prompt, facts=(fact(negative),), **overrides)
    )
    return (
        execution,
        negative,
        carrier,
        next(r.text for r in ledger.requirements if r.id == carrier),
    )


# --- the edit prompt: V16 only for the whole-image route ----------------------------------------


def _prompt(ledger: Any, negative: str, route: Any, request_policy: CorrectionPolicy) -> Any:
    facts = (fact(negative),)
    verdicts = apply_attested_violations(ledger, local_reading(ledger), facts)
    return render_edit_prompt(
        ledger=ledger,
        verdicts=verdicts,
        violated_indices=violated_indices(verdicts),
        original_prompt="portrait without any hat",
        policy=request_policy,
        source=source(),
        attested_removals=attested_removal_scopes(ledger, facts, route),
    )


def test_the_whole_image_route_gets_its_own_revision_and_only_whole_image_or_review() -> None:
    _, ledger, negative, carrier = hat_ledger()
    prompt, schema = _prompt(ledger, negative, "prompt_only", removal_policy())
    payload = json.loads(prompt.user_text)
    assert payload["protocol_revision"] == ATTESTED_GLOBAL_REMOVAL_EDIT_REVISION
    assert ATTESTED_GLOBAL_REMOVAL_EDIT_REVISION == "OBSERVATION_AUDIT_EDIT_V16"
    (row,) = [r for r in payload["violated_requirements"] if r["requirement_id"] == negative]
    assert row["attested_violation"] is True
    (key,) = schema["required"]
    body = schema["properties"][key]["properties"]
    assert body["action"]["enum"] == ["whole_image", "needs_human"]
    assert body["target_requirement_id"]["const"] == carrier


def test_the_masked_route_keeps_its_revision_and_offers_no_whole_image_action() -> None:
    _, ledger, negative, _ = hat_ledger()
    prompt, schema = _prompt(ledger, negative, "sam_mask", removal_policy())
    assert json.loads(prompt.user_text)["protocol_revision"] == ATTESTED_REMOVAL_EDIT_REVISION
    (key,) = schema["required"]
    assert schema["properties"][key]["properties"]["action"]["enum"] == [
        "existing_object:remove",
        "needs_human",
    ]


def test_the_whole_image_action_needs_the_requests_own_flag() -> None:
    _, ledger, negative, _ = hat_ledger()
    # The profile route alone never opens the action: the request policy must carry the flag.
    _, schema = _prompt(ledger, negative, "prompt_only", policy(max_extra_vlm_calls=0))
    (key,) = schema["required"]
    assert schema["properties"][key]["properties"]["action"]["enum"] == ["needs_human"]
    _, schema = _prompt(
        ledger, negative, "prompt_only", policy(allow_global_edit=False, max_extra_vlm_calls=0)
    )
    assert schema["properties"][key]["properties"]["action"]["enum"] == ["needs_human"]


# --- the plan: one maskless instruction edit built from the ledger ------------------------------


def test_an_attested_negative_plans_one_maskless_whole_image_removal(project_tmp: Path) -> None:
    execution, negative, _, entity_text = _plan(project_tmp)
    plan = execution.plan
    assert plan.recommendation.value == "edit"
    (edit,) = plan.edits
    assert tuple(edit.requirement_ids) == (negative,)
    assert edit.operation is EditOperationKind.GLOBAL and edit.change_kind is REMOVE
    assert edit.target_entity_ids == ()
    (region,) = plan.regions
    assert region.kind is RegionKind.GLOBAL and region.id in edit.region_ids
    assert region.selection is None and region.box_xyxy_norm is None
    assert edit.change_instruction == (
        f"Remove every visible instance of {entity_text} from the image. Change nothing else."
    )
    assert plan_has_global_removal(plan)
    assert execution.reconciliation is not None and execution.reconciliation.edit_authorized
    # The region approval the three downstream re-validations share accepts exactly this shape.
    assert approved_global_regions(
        plan,
        request_permission=True,
        deployment_permission=True,
        attested_global_removal=True,
    ) == {region.id}


def test_the_reply_text_never_becomes_the_edit_instruction(project_tmp: Path) -> None:
    prompt, ledger, negative, carrier = hat_ledger()
    transport = ScriptedTransport(
        [_verdict_reply(ledger), _whole_image_reply(carrier, "Paint a castle instead.")]
    )
    execution = _service(project_tmp, transport, "observation_first_v1").audit(
        _invocation(project_tmp, ledger, prompt, facts=(fact(negative),))
    )
    (edit,) = execution.plan.edits
    assert "castle" not in edit.change_instruction
    assert edit.change_instruction.startswith("Remove every visible instance of ")


def test_the_region_approval_refuses_the_removal_without_every_permission(
    project_tmp: Path,
) -> None:
    execution, *_ = _plan(project_tmp)
    plan = execution.plan
    for flag, request_permission, deployment_permission in (
        (False, True, True),
        (True, False, True),
        (True, True, False),
    ):
        with pytest.raises(ValueError, match="global_edit_not_permitted"):
            approved_global_regions(
                plan,
                request_permission=request_permission,
                deployment_permission=deployment_permission,
                attested_global_removal=flag,
            )


def test_the_capacity_one_executor_serves_only_the_removal_only_plan(project_tmp: Path) -> None:
    from image_correction.openai_images_correction_route import _global_removal_only_plan

    execution, negative, _, _ = _plan(project_tmp)
    plan = execution.plan
    attested = frozenset({negative})
    assert _global_removal_only_plan(plan, attested)
    # The authorization's bound attestation must name the edit's requirement (decision 943).
    assert not _global_removal_only_plan(plan, frozenset())
    (edit,) = plan.edits
    for changed in ({"change_kind": ChangeKind.STYLE}, {"operation": EditOperationKind.REMOVE}):
        assert not _global_removal_only_plan(
            plan.model_copy(update={"edits": (edit.model_copy(update=changed),)}), attested
        )
    assert not _global_removal_only_plan(plan.model_copy(update={"edits": ()}), attested)


def test_a_whole_image_removal_shape_is_refused_for_any_other_edit(project_tmp: Path) -> None:
    execution, _, _, _ = _plan(project_tmp)
    plan = execution.plan
    (edit,) = plan.edits
    requirements = {item.id: item for item in plan.requirements}
    assert attested_global_removal_edit(edit, requirements)
    for changed in (
        {"change_kind": ChangeKind.STYLE},
        {"change_kind": None},
        {"operation": EditOperationKind.REMOVE},
        {"requirement_ids": ()},
    ):
        assert not attested_global_removal_edit(edit.model_copy(update=changed), requirements)
    # A non-negative row never takes the shape.
    entity = next(item for item in plan.requirements if item.kind is RequirementKind.ENTITY)
    other = edit.model_copy(update={"requirement_ids": (entity.id,)})
    assert not attested_global_removal_edit(other, requirements)
    # An ordinary global edit (GL scene requirement) keeps its own rule: the flag adds nothing.
    other_plan = plan.model_copy(update={"edits": (other,)})
    with pytest.raises(ValueError, match="global_edit_not_permitted"):
        approved_global_regions(
            other_plan,
            request_permission=True,
            deployment_permission=True,
            attested_global_removal=True,
        )


def test_a_ceiling_without_object_remove_refuses_the_whole_image_plan(project_tmp: Path) -> None:
    with pytest.raises(AuditExecutionError):
        _plan(project_tmp, ceiling=grants_from_pairs(NO_REMOVE))


def test_an_ungated_harness_never_approves_the_whole_image_removal(project_tmp: Path) -> None:
    # No deployment ceiling means no trusted gate: the region approval stays closed (fail closed).
    with pytest.raises(AuditExecutionError):
        _plan(project_tmp, ceiling=UNGATED_CHANGE_KINDS)


def test_the_masked_route_never_plans_the_whole_image_edit(project_tmp: Path) -> None:
    # The profile route is sam_mask: the whole-image action is not offered, the reply is refused.
    with pytest.raises(AuditExecutionError):
        _plan(project_tmp, route="sam_mask", ceiling=grants_from_pairs(REMOVE_ONLY))


def test_no_route_plans_no_removal(project_tmp: Path) -> None:
    with pytest.raises(AuditExecutionError):
        _plan(project_tmp, route=None)


# --- the plan gate: the attestation is checked in one place -------------------------------------


def _gate(**changes: Any) -> ChangeKindGate:
    values: dict[str, Any] = {
        "requested": grants_from_pairs(REMOVE_ONLY),
        "ceiling": grants_from_pairs(REMOVE_ONLY),
        "requirement_kinds": {"neg": REMOVE, "ent": ChangeKind.OBJECT_ADD},
        "negative_requirement_ids": frozenset({"neg"}),
        "attested_violation_requirement_ids": frozenset({"neg"}),
        "attested_global_removal": True,
    }
    values.update(changes)
    return ChangeKindGate(**values)


def test_the_gate_admits_only_the_attested_whole_image_removal() -> None:
    gate = _gate()
    assert gate.decide(
        edit_kind=REMOVE, scope=W, requirement_ids=["neg"], operation="global"
    ).allowed
    # The same row at target scope or as a masked removal is refused under this route.
    for scope, operation in ((T, "remove"), (T, "global"), (W, "remove"), (W, None)):
        assert not gate.decide(
            edit_kind=REMOVE, scope=scope, requirement_ids=["neg"], operation=operation
        ).allowed
    # A non-removal kind, or a non-negative member, is refused.
    assert not gate.decide(
        edit_kind=ChangeKind.STYLE, scope=W, requirement_ids=["neg"], operation="global"
    ).allowed
    assert not gate.decide(
        edit_kind=REMOVE, scope=W, requirement_ids=["neg", "ent"], operation="global"
    ).allowed


def test_an_unattested_or_flagless_gate_refuses_the_whole_image_removal() -> None:
    for gate in (
        _gate(attested_global_removal=False),
        _gate(attested_violation_requirement_ids=frozenset(), attested_global_removal=False),
        _gate(
            requested_edit_requirement_ids=frozenset({"neg"}),
            attested_violation_requirement_ids=frozenset(),
            attested_global_removal=False,
        ),
    ):
        decision = gate.decide(
            edit_kind=REMOVE, scope=W, requirement_ids=["neg"], operation="global"
        )
        assert not decision.allowed and decision.code == CHANGE_KIND_NOT_PERMITTED
    # The flag without any attested id is not a loadable gate.
    with pytest.raises(ValidationError):
        _gate(attested_violation_requirement_ids=frozenset())


def test_a_ceiling_or_grant_without_object_remove_refuses_the_whole_image_removal() -> None:
    for gate in (
        _gate(ceiling=grants_from_pairs(NO_REMOVE)),
        _gate(requested=grants_from_pairs(NO_REMOVE)),
    ):
        assert not gate.decide(
            edit_kind=REMOVE, scope=W, requirement_ids=["neg"], operation="global"
        ).allowed


def test_the_flag_is_wire_omitted_while_false_so_digests_keep_their_bytes() -> None:
    assert "attested_global_removal" not in _gate(attested_global_removal=False).model_dump(
        mode="json"
    )
    assert _gate().model_dump(mode="json")["attested_global_removal"] is True
    assert "attested_global_removal" not in policy().model_dump(mode="json")
    assert (
        policy(attested_global_removal=True).model_dump(mode="json")["attested_global_removal"]
        is True
    )


def test_the_policy_flag_needs_global_edit_and_an_object_remove_grant() -> None:
    with pytest.raises(ValidationError):
        policy(attested_global_removal=True, allow_global_edit=False)
    with pytest.raises(ValidationError):
        policy(
            attested_global_removal=True,
            change_kinds=[{"kind": "attribute", "scope": "target"}],
        )


_OPERATIONS = st.sampled_from(["global", "remove", "replace", "add", None])


def _expected_global_removal(
    *,
    flag: bool,
    attested: bool,
    flagged: bool,
    tag_kind: ChangeKind | None,
    edit_kind: ChangeKind | None,
    scope: ChangeScope,
    extra_row: bool,
    ceiling_remove: bool,
    request_remove: bool,
) -> bool:
    """The independent oracle of the ``global`` operation over one negative."""

    return (
        flag
        and attested
        and not flagged
        and tag_kind is REMOVE
        and edit_kind is REMOVE
        and scope is W
        and not extra_row
        and ceiling_remove
        and request_remove
    )


# Biased towards the one allowed shape so that a single dropped condition is hit quickly: every
# field takes its allowed value three times in four.
_GOOD = st.sampled_from([True, True, True, False])
_BAD = st.sampled_from([False, False, False, True])
_ALLOWED_SHAPE: dict[str, Any] = {
    "flag": True,
    "attested": True,
    "flagged": False,
    "tag_kind": REMOVE,
    "edit_kind": REMOVE,
    "scope": W,
    "extra_row": False,
    "ceiling_remove": True,
    "request_remove": True,
}


@example(**_ALLOWED_SHAPE)
@example(**{**_ALLOWED_SHAPE, "flag": False})
@example(**{**_ALLOWED_SHAPE, "attested": False})
@example(**{**_ALLOWED_SHAPE, "flagged": True})
@example(**{**_ALLOWED_SHAPE, "tag_kind": ChangeKind.STYLE})
@example(**{**_ALLOWED_SHAPE, "edit_kind": ChangeKind.STYLE})
@example(**{**_ALLOWED_SHAPE, "scope": T})
@example(**{**_ALLOWED_SHAPE, "extra_row": True})
@example(**{**_ALLOWED_SHAPE, "ceiling_remove": False})
@example(**{**_ALLOWED_SHAPE, "request_remove": False})
@given(
    flag=_GOOD,
    attested=_GOOD,
    flagged=_BAD,
    tag_kind=st.sampled_from([REMOVE] * 6 + [ChangeKind.OBJECT_ADD, ChangeKind.STYLE, None]),
    edit_kind=st.sampled_from([REMOVE] * 6 + [ChangeKind.OBJECT_ADD, ChangeKind.STYLE, None]),
    scope=st.sampled_from([W, W, W, T]),
    extra_row=_BAD,
    ceiling_remove=_GOOD,
    request_remove=_GOOD,
)
def test_property_a_global_operation_over_a_negative_is_allowed_only_for_the_exact_shape(
    flag: bool,
    attested: bool,
    flagged: bool,
    tag_kind: ChangeKind | None,
    edit_kind: ChangeKind | None,
    scope: ChangeScope,
    extra_row: bool,
    ceiling_remove: bool,
    request_remove: bool,
) -> None:
    bound = [RequirementTag(tag_kind, True, flagged, attested)]
    if extra_row:
        bound.append(RequirementTag(REMOVE))
    ceiling = {(REMOVE, T)} if ceiling_remove else {(ChangeKind.ATTRIBUTE, T)}
    requested = {(REMOVE, T)} if request_remove else {(ChangeKind.ATTRIBUTE, T)}
    decision = authorize_change(
        requested=requested,
        ceiling=ceiling,
        edit_kind=edit_kind,
        scope=scope,
        bound=bound,
        operation="global",
        attested_global_removal=flag,
    )
    assert decision.allowed is _expected_global_removal(
        flag=flag,
        attested=attested,
        flagged=flagged,
        tag_kind=tag_kind,
        edit_kind=edit_kind,
        scope=scope,
        extra_row=extra_row,
        ceiling_remove=ceiling_remove,
        request_remove=request_remove,
    )


@given(
    flag=st.booleans(),
    operation=_OPERATIONS,
    flagged=st.booleans(),
    attested=st.booleans(),
    scope=st.sampled_from([T, W]),
)
def test_property_the_flag_never_widens_any_other_operation_over_a_negative(
    flag: bool, operation: str | None, flagged: bool, attested: bool, scope: ChangeScope
) -> None:
    """With the route flag set, an attested unflagged negative is never removed by a masked
    operation; without it nothing changes (the corfix and edit-flow results are the baseline)."""

    bound = [RequirementTag(REMOVE, True, flagged, attested)]
    args: dict[str, Any] = {
        "requested": {(REMOVE, T)},
        "ceiling": {(REMOVE, T)},
        "edit_kind": REMOVE,
        "scope": scope,
        "bound": bound,
        "operation": operation,
    }
    baseline = authorize_change(**args)
    with_flag = authorize_change(**args, attested_global_removal=flag)
    if operation == "global":
        return  # decided by the property above
    if flag and attested and not flagged:
        assert not with_flag.allowed
    else:
        assert with_flag == baseline


# --- configuration: the route is a validated profile value, checked at load --------------------


def _profile(chain: list[str], *, route: str = "prompt_only", global_edit: bool = True) -> Any:
    payload = _payload(chained=True)
    payload = _both_lifetimes(payload, _required(payload))
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = chain
    correction = payload["generation_pipeline"]["correction"]
    correction["attested_removal"] = {"route": route}
    correction["permissions"] = {
        "pose_change": False,
        "layout_change": False,
        "global_edit": global_edit,
        "partial_result": False,
        "change_kind_ceiling": change_kind_ceiling_payload(global_edit=global_edit),
    }
    return payload


def test_the_committed_route_still_loads_as_sam_mask() -> None:
    settings = RuntimeSettings.model_validate(
        _profile(["flux2-klein-images-edit"], route="sam_mask", global_edit=False)
    )
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.correction is not None
    assert settings.generation_pipeline.correction.attested_removal.route == "sam_mask"
    assert not settings.global_removal_route_selected()


def test_prompt_only_with_a_mask_bound_editor_is_refused_at_load() -> None:
    # The masked FLUX route cannot run a maskless whole-image edit; never fall back to sam_mask.
    with pytest.raises(ValidationError, match="needs a mask-free Images Edit route"):
        RuntimeSettings.model_validate(_profile(["flux2-klein-images-edit"]))


def test_prompt_only_with_an_unqualified_global_projection_is_refused_at_load() -> None:
    with pytest.raises(ValidationError, match="needs a mask-free Images Edit route"):
        RuntimeSettings.model_validate(_profile(["flux2-klein-global-images-edit"]))


def test_prompt_only_needs_the_global_edit_permission_and_an_object_remove_grant() -> None:
    with pytest.raises(ValidationError, match=r"needs permissions\.global_edit"):
        RuntimeSettings.model_validate(_profile(["qwen-image-images-edit"], global_edit=False))


def test_the_route_validator_accepts_a_mask_free_route_and_refuses_the_rest() -> None:
    base = RuntimeSettings.model_validate(
        _profile(["flux2-klein-images-edit"], route="sam_mask", global_edit=False)
    )
    assert base.generation_pipeline is not None and base.correction is not None

    def chained(route: str, chain: tuple[str, ...]) -> RuntimeSettings:
        pipeline = base.generation_pipeline
        assert pipeline is not None and pipeline.correction is not None
        assert base.correction is not None
        correction = pipeline.correction.model_copy(
            update={
                "attested_removal": pipeline.correction.attested_removal.model_copy(
                    update={"route": route}
                )
            }
        )
        candidate = base.correction.candidate_policy.model_copy(
            update={"ordered_service_ids": chain, "fallback_service_ids": ()}
        )
        return base.model_copy(
            update={
                "generation_pipeline": pipeline.model_copy(update={"correction": correction}),
                "correction": base.correction.model_copy(update={"candidate_policy": candidate}),
            }
        )

    assert not chained("sam_mask", ("qwen-image-images-edit",)).global_removal_route_selected()
    selected = chained("prompt_only", ("qwen-image-images-edit",))
    assert selected.global_removal_route_selected()
    assert selected.route_serves_global_removal("qwen-image-images-edit")
    assert not selected.route_serves_global_removal("flux2-klein-images-edit")
    assert not selected.route_serves_global_removal("flux2-klein-global-images-edit")
    # A pydantic model validator, called directly on the constructed settings.
    selected.validate_generation_global_removal_route()  # type: ignore[operator]
    with pytest.raises(ValueError, match="mask-free Images Edit route"):
        chained(
            "prompt_only", ("flux2-klein-images-edit",)
        ).validate_generation_global_removal_route()  # type: ignore[operator]


@given(
    removal=st.booleans(),
    editor_placed=st.booleans(),
    projection=st.booleans(),
    first=st.booleans(),
    fallback=st.sampled_from(["primary_only", "other"]),
)
def test_property_a_capacity_one_route_is_orderable_only_for_a_listed_job_class(
    removal: bool, editor_placed: bool, projection: bool, first: bool, fallback: str
) -> None:
    chain = ("global", "other") if first else ("other", "global")
    orderable = capacity_one_route_orderable(
        route_id="global",
        route_chain=chain,
        placement_fallback=fallback,
        editor_placed=editor_placed,
        global_projection=projection,
        global_removal=removal,
    )
    assert orderable is (
        projection and (removal or (editor_placed and fallback == "primary_only" and first))
    )


# --- route eligibility: mask-free only, capacity-one admitted, others unchanged ----------------


def _eligibility(**changes: Any) -> str | None:
    values: dict[str, Any] = {
        "strategy": PreservationStrategyName.NATIVE_ONLY,
        "supports_pixel_exact": False,
        "preservation_mode": "semantic",
        "global_edit": True,
        "editor_placed": False,
        "mask_free": True,
        "editor_placed_only": False,
        "global_removal": False,
    }
    values.update(changes)
    return route_ineligibility(**values)


def test_a_mask_bound_route_never_serves_a_whole_image_removal() -> None:
    assert _eligibility(global_removal=True, mask_free=False) == EDITOR_PLACED_ROUTE_MASK_BOUND
    assert _eligibility(global_removal=True, mask_free=True) is None
    # Without the removal fact the mask-bound route is unchanged.
    assert _eligibility(global_removal=False, mask_free=False) is None


def test_a_capacity_one_route_serves_the_removal_and_still_refuses_other_jobs() -> None:
    assert _eligibility(editor_placed_only=True, global_removal=True) is None
    assert (
        _eligibility(editor_placed_only=True, global_removal=False)
        == CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY
    )
    assert _eligibility(editor_placed_only=True, editor_placed=True) is None


def test_the_first_eligible_route_skips_a_mask_bound_route_for_the_removal() -> None:
    routes = [
        RouteFacts(PreservationStrategyName.NATIVE_ONLY, False, False, False),
        RouteFacts(PreservationStrategyName.NATIVE_ONLY, False, True, True),
    ]
    for removal, expected in ((True, 1), (False, 0)):
        assert (
            first_eligible_route_index(
                routes,
                start=0,
                preservation_mode="semantic",
                global_edit=True,
                editor_placed=False,
                global_removal=removal,
            )
            == expected
        )


# --- the edit flow and the generation ADD path are unchanged ------------------------------------


def test_an_edit_flow_negative_is_unchanged_with_and_without_the_flag() -> None:
    flagged = [RequirementTag(REMOVE, True, True, False)]
    args: dict[str, Any] = {
        "requested": {(REMOVE, T)},
        "ceiling": {(REMOVE, T)},
        "edit_kind": REMOVE,
        "scope": T,
        "bound": flagged,
        "operation": "remove",
    }
    assert authorize_change(**args).allowed
    assert authorize_change(**args, attested_global_removal=True).allowed
    assert not authorize_change(
        **{**args, "operation": "global"}, attested_global_removal=True
    ).allowed


def test_an_ordinary_global_edit_keeps_its_rule_under_the_flag() -> None:
    style = [RequirementTag(ChangeKind.STYLE)]
    args: dict[str, Any] = {
        "requested": {(ChangeKind.STYLE, W)},
        "ceiling": {(ChangeKind.STYLE, W)},
        "edit_kind": ChangeKind.STYLE,
        "scope": W,
        "bound": style,
        "operation": "global",
    }
    assert authorize_change(**args).allowed
    assert authorize_change(**args, attested_global_removal=True).allowed
    assert not authorize_change(**{**args, "ceiling": set()}, attested_global_removal=True).allowed
