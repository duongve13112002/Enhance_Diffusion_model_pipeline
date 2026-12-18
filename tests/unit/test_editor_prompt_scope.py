"""Exact editor prompt contracts for a typed, reviewed removal and V06 literals."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.contracts import CorrectionPolicy
from image_correction.correction_pipeline import (
    SupportStatus,
    _request_binding_problem,
    _withheld_kwargs,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.edit_rewrite_execution import prepare_edit_rewrite_support
from image_correction.editor_contracts import (
    KEEP_LAYOUT_TEXT,
    KEEP_POSE_TEXT,
    MaskTransport,
    RequirementDisposition,
    RewrittenIntent,
)
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.local_editor import compile_sdxl_clip_instruction
from image_correction.merged_vlm_edit import MergedEditPlanner
from image_correction.openai_images_editor import compile_images_edit_instruction
from image_correction.prompts import PromptFormat
from image_correction.reference_multipass import (
    ReferencePass,
    ReferencePassExecution,
    ReferencePassRefusalError,
    retarget_pass_source,
)
from image_correction.reference_prompt_compiler import (
    compile_flux_reference_edit_instruction,
    compile_gemini_instruction,
    compile_qwen_indexed_instruction,
)
from image_correction.support_assembly import CandidateApproval, assemble_correction_pipeline_input
from image_correction.support_preview import (
    FrozenSupportPreview,
    create_support_preview,
)
from tests.unit.test_reference_prompt_compiler import build_request
from tests.unit.test_removal_requested_edit import IMPERATIVE, edit_plan, flagged_ledger
from tests.unit.test_support_assembly import (
    SamExecutor,
    _approved,
    _mask,
    _request,
    with_operation,
    with_plan,
)
from tests.unit.test_support_preview import settings


def removal_work(*, rewrite: bool = False):
    plan = edit_plan(*IMPERATIVE[0])
    request = _request()
    assert request.evidence is not None
    digest = canonical_plan_sha256(plan)
    provenance = request.reviewed_plan.provenance.model_copy(update={"plan_sha256": digest})
    request = replace(
        request,
        reviewed_plan=ReviewedPlanReplay(plan=plan, provenance=provenance),
        support_preview_settings=settings(),
        evidence=replace(request.evidence, plan_sha256=digest),
    )
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    region_id = plan.regions[0].id
    approval = CandidateApproval(
        candidate_id=preview.regions[0].candidate_ids[0],
        sam_response_sha256=preview.sam_response_sha256,
    )
    request = replace(
        request,
        frozen_support_preview=payload,
        evidence=replace(
            request.evidence,
            preview_artifact_id="preview-1",
            preview_sha256=hashlib.sha256(payload).hexdigest(),
            accepted_candidates={region_id: approval},
        ),
    )
    if rewrite:
        original = IMPERATIVE[0][0]
        # Model response and registry doubles. Admission, overlay and compilation are real.
        shown = SimpleNamespace(original=SimpleNamespace(raw_content=original), concepts=())
        call = SimpleNamespace(rendered=SimpleNamespace(request=shown))
        outcome = SimpleNamespace(prompt=original, image_references=(), call=call)
        result = MergedEditPlanner.rewrite(
            SimpleNamespace(_leak_min_span_bytes=24, _candidate_check="structured_only"),
            SimpleNamespace(outcome=outcome),
            flagged_ledger(*IMPERATIVE[0]),
            original_text=original,
            original_format=PromptFormat.NATURAL_LANGUAGE,
            policy=request.policy,
        )
        assert result.binding is not None and result.binding.check_reason == "preservation_proven"
        request, decision = prepare_edit_rewrite_support(
            registry=SimpleNamespace(edit_rewrite=lambda _: result.binding),
            authorization=SimpleNamespace(job_id=request.job_id, support_request=request),
            support=request,
            route_has_rewrite_form=True,
            resolved=SimpleNamespace(
                settings=SimpleNamespace(merged_vlm=SimpleNamespace(mode="on"))
            ),
        )
        assert decision.applied
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert work.edit_request is not None
    assert _request_binding_problem(work, work.edit_request) is None
    return work, plan


def test_consumed_entity_stays_in_verification_but_not_editor_protection() -> None:
    work, plan = removal_work()
    request = work.edit_request
    assert request is not None
    frozen = {item.requirement_id: item for item in work.requirements}
    removed_id = next(row.id for row in plan.requirements if row.text == "hat")
    edit_id = plan.edits[0].requirement_ids[0]
    assert not frozen[removed_id].applicable
    assert frozen[edit_id].mandatory and frozen[edit_id].applicable
    assert removed_id not in {item.requirement_id for item in request.requirements}
    assert _withheld_kwargs(work).get("withheld_requirement_ids") == (removed_id,)
    text = compile_images_edit_instruction(
        request, projection="flux_correction_compact_v1", reference_tag_style=None
    ).text
    assert "\n- remove the hat\n" in text
    assert "\nPreserve:\n- A cat\n" in text and "\n- hat\n" not in text
    assert text == compile_flux_plan_prompt(
        plan, projection="flux_correction_compact_v1", mask_transport=MaskTransport.NATIVE_MASK
    )


def test_decision_409_rewrite_exempts_only_the_authorized_membership_change() -> None:
    work, plan = removal_work(rewrite=True)
    request = work.edit_request
    assert request is not None and request.rewritten_intent is not None
    assert request.rewritten_intent.keep_pose and request.rewritten_intent.keep_layout
    instruction = compile_images_edit_instruction(
        request, projection="flux_correction_compact_v1", reference_tag_style=None
    )
    assert "\n- remove the hat\n" in instruction.text
    assert KEEP_LAYOUT_TEXT not in instruction.text and KEEP_POSE_TEXT not in instruction.text
    assert (
        "Keep the layout of the scene as in the source: the position, size and arrangement of "
        "everything except what the requested change removes, replaces or adds."
    ) in instruction.text
    assert (
        "Keep the pose of every person, animal and object as in the source, except what the "
        "requested change removes, replaces or adds."
    ) in instruction.text
    assert instruction.text == compile_flux_plan_prompt(
        plan,
        projection="flux_correction_compact_v1",
        mask_transport=MaskTransport.NATIVE_MASK,
        rewritten_intent=request.rewritten_intent,
    )
    print(f"decision-409 compiled SHA-256 {instruction.sha256}")


@pytest.mark.parametrize("literal", ["{{name}}", "{{ tên }}", "{{"])
def test_v06_copies_nonreserved_braces_into_the_exact_prompt(literal: str) -> None:
    text = f"Write {literal}."
    request = build_request(transport=MaskTransport.NATIVE_MASK, change_instruction=text)
    assert text in compile_edit_instruction(request).text


@pytest.mark.parametrize("marker", ["PRESERVE_CONTENT_TEXT", "REWRITTEN_INTENT_TEXT"])
def test_v06_reserved_names_are_refused_without_a_bound_rewrite(marker: str) -> None:
    request = build_request(change_instruction=f"Write {{{{{marker}}}}}.")
    with pytest.raises(ValueError, match="reserved V06 template marker"):
        compile_edit_instruction(request)


@pytest.mark.parametrize("projection", ["v06", "flux_indexed", "qwen_angle", "picture_n", "gemini"])
def test_the_same_scoped_keep_rule_reaches_each_renderer(projection: str) -> None:
    work, _ = removal_work(rewrite=True)
    request = work.edit_request
    assert request is not None
    if projection == "gemini":
        request = request.model_copy(
            update={"selected_mask_transport": MaskTransport.NONE, "native_mask": None}
        )
        compiled = compile_gemini_instruction(request)
    elif projection == "v06":
        compiled = compile_edit_instruction(request)
    elif projection == "flux_indexed":
        compiled = compile_flux_reference_edit_instruction(request)
    else:
        compiled = compile_qwen_indexed_instruction(request, reference_tag_style=projection)
    assert KEEP_LAYOUT_TEXT not in compiled.text and KEEP_POSE_TEXT not in compiled.text
    assert compiled.text.count("requested change removes, replaces or adds.") == 2
    assert "remove the hat" in compiled.text


def test_multipass_drops_pending_identity_and_keeps_an_independent_equal_label() -> None:
    request = build_request()
    pending = request.requirements[1]
    retained = pending.model_copy(update={"requirement_id": "independent"})
    scope = ReferencePass("object", (request.edits[0].edit_id,), (), ())
    execution = ReferencePassExecution(
        scope, 1, request.source, frozenset({pending.requirement_id}), ()
    )
    goal = request.preservation[0].model_copy(update={"text": pending.text})
    ambiguous = request.model_copy(update={"preservation": (goal,)})
    with pytest.raises(ReferencePassRefusalError, match="editor_preservation_provenance_unbound"):
        retarget_pass_source(ambiguous, request.source, execution)
    original = ambiguous.model_copy(
        update={
            "requirements": (*request.requirements, retained),
            "preservation": (
                goal.model_copy(
                    update={
                        "bound_requirement_ids": (
                            pending.requirement_id,
                            retained.requirement_id,
                        )
                    }
                ),
            ),
        }
    )
    projected = retarget_pass_source(original, original.source, execution)
    assert pending not in projected.requirements and retained in projected.requirements
    assert projected.preservation == original.preservation


def test_sdxl_excludes_negative_constraint_from_the_positive_prompt() -> None:
    request = build_request(transport=MaskTransport.NATIVE_MASK)
    keep = request.requirements[1]
    absence = keep.model_copy(
        update={"text": "No duplicate hat", "disposition": RequirementDisposition.CONSTRAINT}
    )
    projected = request.model_copy(update={"requirements": (request.requirements[0], absence)})
    original = compile_sdxl_clip_instruction(request)
    compiled = compile_sdxl_clip_instruction(projected)
    assert absence.requirement_id not in projected.edits[0].requirement_ids
    assert absence.text not in compiled.text and keep.text not in compiled.text
    assert compiled.text == original.text
    assert compiled.sha256 == original.sha256
    assert compiled.template_sha256 == original.template_sha256


LEGACY_RENDERERS = (
    "flux_compact",
    "flux_indexed",
    "qwen_angle",
    "picture_n",
    "gemini",
    "v06",
    "sdxl",
)
# Exact compiled UTF-8 bytes and template hashes from the f505c973 renderer replay.
LEGACY_HASHES = {
    "flux_compact": (
        "028ed055424679698ac24b01d253b18913a11464b8bce35b567a3dad21182c3b",
        "d9f3d2f9177dff51f2d31b87fd649c433717043819a6dce7ccd1b0e6b2d95e83",
    ),
    "flux_indexed": (
        "6fbc569f4d21e47d114e05e920c0f536cf6447fcda74eecd6911aac3a90011fe",
        "91afb968b9b5d147ea79d5644b3df468b4776426e9f5aa1a3cbe9aed04b01a8c",
    ),
    "qwen_angle": (
        "bdac26bc87b27ffd7e6be631477898a75fa8cb2ac5b804235bf33c7736be3117",
        "c221567da2f188730e9de790b553df8c94d1bb48f59f99b8e0479c29e8e5dc44",
    ),
    "picture_n": (
        "bdac26bc87b27ffd7e6be631477898a75fa8cb2ac5b804235bf33c7736be3117",
        "6f330f6e6c1179591de77a4688600ac093423fa141138050e67fd814ba9f725d",
    ),
    "gemini": (
        "dce9c6cef7c5a652e6d9c27f40a5917376202dd30f475b97568afb777c55ae6a",
        "5450ae7a67b8bbf43290aef4464b557f34b09d8d8c6c7e4f8ebccd79b0a43b87",
    ),
    "v06": (
        "a77ad170e1f1acbe1b7c287db3e7b469802eab92e665c4a39e34d93169d87596",
        "c742bc95391d5c92615fa08bd089f8e7cb283a14296674362eaa080a29b183e7",
    ),
    "sdxl": (
        "f0d4d52869568e72eddcf3b9566496240189d16845acb16329dc6e85f6ae1f6d",
        "6c27356111d02f6a5fb8c7bbbd47d243aa0287fe4d5d625e6a092e617dc0b22a",
    ),
}


def _extra_requirements(payload: dict[str, Any]) -> None:
    row = payload["requirements"][0]
    payload["requirements"].extend(
        (
            dict(
                row,
                id="negative-control",
                kind="negative",
                text="No duplicate label.",
                status="satisfied",
                observation_type="not_observed",
            ),
            dict(
                row,
                id="na-control",
                text="An inapplicable item.",
                status="not_applicable",
                observation_type="not_applicable",
            ),
        )
    )


def compiled_legacy_control(renderer: str):
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _approved(with_plan(_request(), _extra_requirements), executor)
    if renderer != "sdxl":
        support = replace(
            support,
            rewritten_intent=RewrittenIntent(
                text="Fix only the visible item.",
                keep_pose=True,
                keep_layout=True,
            ),
        )
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    request = work.edit_request
    assert request is not None and _request_binding_problem(work, request) is None
    if renderer == "v06":
        return compile_edit_instruction(request)
    if renderer == "sdxl":
        return compile_sdxl_clip_instruction(request)
    if renderer == "gemini":
        maskless = request.model_copy(
            update={"selected_mask_transport": MaskTransport.NONE, "native_mask": None}
        )
        return compile_gemini_instruction(maskless)
    if renderer == "flux_compact":
        compiled = compile_images_edit_instruction(
            request, projection="flux_correction_compact_v1", reference_tag_style=None
        )
        assert compiled.text == compile_flux_plan_prompt(
            support.reviewed_plan.plan,
            projection="flux_correction_compact_v1",
            mask_transport=MaskTransport.NATIVE_MASK,
            rewritten_intent=request.rewritten_intent,
        )
        return compiled
    if renderer == "flux_indexed":
        return compile_flux_reference_edit_instruction(request)
    return compile_qwen_indexed_instruction(request, reference_tag_style=renderer)


@pytest.mark.parametrize("renderer", LEGACY_RENDERERS)
def test_unscoped_renderers_match_f505c973_bytes(renderer: str) -> None:
    compiled = compiled_legacy_control(renderer)
    expected_text, expected_template = LEGACY_HASHES[renderer]
    assert hashlib.sha256(compiled.text.encode("utf-8")).hexdigest() == expected_text
    assert (compiled.sha256, compiled.template_sha256) == (expected_text, expected_template)


@pytest.mark.parametrize("operation", ["attribute", "reshape_pose"])
def test_non_membership_targets_keep_plain_rewrite_scope(operation: str) -> None:
    from image_correction.editor_projection import membership_targets

    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    if operation == "reshape_pose":
        support = with_operation(
            _request("footprint"),
            operation,
            CorrectionPolicy(
                allow_pose_change=True,
                allow_layout_change=True,
                placement_approval="approved_scope",
                preservation_mode="semantic",
            ),
        )
    else:
        support = _approved(_request(), executor)
    edit = support.reviewed_plan.plan.edits[0]
    assert edit.target_entity_ids
    targets = membership_targets(edit)
    assert targets == ()
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    request = work.edit_request
    assert request is not None and request.edits[0].membership_target_ids == ()
    # Exercise both renderer flags on the scoped wire projection. Production pose permission
    # decides which flags the rewrite carries independently of operation classification.
    rewrite = RewrittenIntent(text="Fix only the visible item.", keep_pose=True, keep_layout=True)
    text = compile_edit_instruction(request.model_copy(update={"rewritten_intent": rewrite})).text
    assert KEEP_LAYOUT_TEXT in text and KEEP_POSE_TEXT in text


def test_wire_accepts_a_fully_deferred_goal_and_refuses_an_unbound_assignment() -> None:
    original = build_request()
    pending_id = original.requirements[1].requirement_id
    goal = original.preservation[0].model_copy(update={"bound_requirement_ids": (pending_id,)})
    original = original.model_copy(update={"preservation": (goal,)})
    scope = ReferencePass("object", (original.edits[0].edit_id,), (), ())
    execution = ReferencePassExecution(scope, 1, original.source, frozenset({pending_id}), ())
    current = retarget_pass_source(original, original.source, execution)
    assert current.preservation == () and current.edits[0].preservation_ids == ()
    assert original.edits[0].preservation_ids
    fields = {name: getattr(current, name) for name in type(current).model_fields}
    with pytest.raises(ValidationError, match="edit references an unknown preservation item"):
        type(current)(**{**fields, "edits": original.edits})
    with pytest.raises(ValidationError, match="every preservation item must be assigned"):
        type(current)(**{**fields, "preservation": original.preservation})


def test_scoped_removal_reclassifies_independent_absence_and_inapplicability() -> None:
    from image_correction.editor_projection import editor_requirements

    _, removal = removal_work()
    control = with_plan(_request(), _extra_requirements).reviewed_plan.plan
    edit = control.edits[0]
    extra = control.requirements
    plan = removal.model_copy(
        update={
            "edits": (*removal.edits, edit),
            "requirements": (*removal.requirements, *extra),
        }
    )
    active, excluded = editor_requirements(plan, removal.edits)
    by_id = {item.requirement_id: item.disposition for item in active}
    assert by_id["negative-control"] is RequirementDisposition.CONSTRAINT
    assert "na-control" not in by_id and "na-control" in excluded
    assert all(row.id in excluded for row in removal.requirements if row.text == "hat")

    independent, excluded = editor_requirements(plan, (edit,))
    by_id = {item.requirement_id: item.disposition for item in independent}
    assert by_id["negative-control"] is RequirementDisposition.PROTECT
    assert by_id["na-control"] is RequirementDisposition.PROTECT
    assert not excluded
