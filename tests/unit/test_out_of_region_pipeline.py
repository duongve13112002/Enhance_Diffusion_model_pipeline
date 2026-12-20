"""B4a: a dropped edit never reaches the editor and its requirement keeps the job from passing.

Decisions 375-378, 384 (R-261). The route, editor and visual verifier are labelled doubles that
record what they were sent; assembly, the composer, the pipeline and the result gate are real.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from out_of_region_fixtures import (
    DROPPED_TEXTS,
    KEPT_TEXTS,
    PROMPT,
    TwoRegionSam,
    masked_request,
    two_edit_plan,
)
from PIL import Image
from test_support_assembly import SOURCE, _mask

from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_contract_editor,
)
from image_correction.correction_pipeline import PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    RawCandidateProvenance,
)
from image_correction.support_assembly import SupportAssemblyRequest
from image_correction.verification_contracts import (
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)
from image_correction.visual_composition import (
    ReviewedVisualContext,
    VisualCompositionError,
    build_visual_verification_request,
)
from tests.registry_authority_fixtures import review_registry

USER_ON_A = _mask((0, 0, 4, 4))


class Recorder:
    """What the route doubles saw."""

    def __init__(self, statuses: dict[str, str]) -> None:
        self.statuses = statuses
        self.editor_requests: list[Any] = []
        self.visual_kwargs: list[dict[str, Any]] = []
        self.binding: Any = None


def run(
    request: SupportAssemblyRequest,
    sam: TwoRegionSam,
    statuses: dict[str, str],
    on_visual: Callable[..., None] | None = None,
) -> tuple[Any, Recorder]:
    seen = Recorder(statuses)

    def editor(edit_request):  # type: ignore[no-untyped-def]
        seen.editor_requests.append(edit_request)
        with Image.open(io.BytesIO(edit_request.source.data)) as opened:
            image = opened.convert("RGB")
        image.putpixel((1, 1), (90, 100, 110))
        output = io.BytesIO()
        image.save(output, format="PNG")
        data = output.getvalue()
        sha = hashlib.sha256(data).hexdigest()
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="candidate-1",
                role=ImageRole.CANDIDATE,
                sha256=sha,
                media_type=ImageMediaType.PNG,
                size={"width": 8, "height": 8},
                byte_count=len(data),
            ),
            data=data,
        )
        return EditorResult(
            request_id=edit_request.request_id,
            capability_id=edit_request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="candidate-provenance-1",
                request_id=edit_request.request_id,
                capability_id=edit_request.capabilities.capability_id,
                raw_candidate_image_id="candidate-1",
                raw_candidate_sha256=sha,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
            ),
        )

    def visual(edit_request, result, technical, **kwargs):  # type: ignore[no-untyped-def]
        seen.visual_kwargs.append(kwargs)
        if on_visual is not None:
            on_visual(edit_request, result, technical, kwargs)
        work = seen.binding.work
        context = VerificationValidationContext(
            requirements=tuple(
                {
                    "requirement_id": item.requirement_id,
                    "mandatory": item.mandatory,
                    "applicable": item.applicable,
                }
                for item in work.requirements
            ),
            preservation_goals=tuple(
                {"preservation_id": item.preservation_id, "mandatory": item.mandatory}
                for item in work.preservation_goals
            ),
        )
        payload = VerificationPayload.validate_payload(
            {
                "schema_version": "0.5",
                "stage": "verify",
                "checks": [
                    {
                        "requirement_id": item.requirement_id,
                        "status": seen.statuses[item.requirement_id],
                        "evidence": "The reviewer-bound reading of this requirement.",
                    }
                    for item in work.requirements
                ],
                "preservation_checks": [
                    {
                        "preservation_id": item.preservation_id,
                        "status": "passed",
                        "evidence": "The reviewed preservation goal remains satisfied.",
                    }
                    for item in work.preservation_goals
                ],
                "new_issues": [],
                "uncertainties": [],
                "recommendation": (
                    "accept" if set(seen.statuses.values()) == {"satisfied"} else "reject"
                ),
            },
            context=context,
        )
        assert result.candidate is not None
        return VerificationReport(
            payload=payload,
            provenance=VerificationProvenance(
                independence_scope="model",
                verifier_provider_id="gemini",
                verifier_model_id="verifier-model",
                planner_provider_id="qwen-requirement-planner",
                planner_model_id="qwen3.5-2b",
                evidence_source="live_service",
                prompt_revision="V06",
                prompt_sha256=request.reviewed_plan.provenance.prompt_sha256,
                source_sha256=edit_request.source.descriptor.sha256,
                candidate_sha256=result.candidate.descriptor.sha256,
            ),
        )

    capability = request.capabilities
    assert capability is not None
    route = CorrectionEditorRoute(
        verify_with_diagnostic_support=False,
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=1024 * 1024,
            max_image_pixels=64,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
    )
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    )
    seen.binding = composer.compose("execution-1", request)
    return seen.binding.runner(seen.binding.work), seen


def test_the_dropped_requirement_is_judged_and_an_unchanged_one_is_not_met() -> None:
    request, sam = masked_request(USER_ON_A)
    result, seen = run(request, sam, {"q1": "satisfied", "q2": "violated"})
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert result.dropped_edit_ids == ("ed2",)
    assert result.final_decision is not None
    assert len(seen.editor_requests) == 1
    # The verifier was asked about the dropped requirement beside the editor's own.
    assert seen.visual_kwargs == [{"withheld_requirement_ids": ("q2",)}]
    assert result.frozen_registries is not None
    assert {item.requirement_id for item in result.frozen_registries.requirements} == {"q1", "q2"}


def test_what_the_editor_was_sent_and_compiled_names_only_the_kept_edit() -> None:
    request, sam = masked_request(USER_ON_A)
    result, seen = run(request, sam, {"q1": "satisfied", "q2": "violated"})
    (sent,) = seen.editor_requests
    assert [edit.edit_id for edit in sent.edits] == ["ed1"]
    assert result.compiled_instruction is not None
    compiled = result.compiled_instruction.text
    for text in DROPPED_TEXTS:
        assert text not in compiled
    assert KEPT_TEXTS[0] in compiled


def test_a_job_with_no_drop_does_not_change_the_verifier_call() -> None:
    request, sam = masked_request(_mask((0, 0, 8, 8)))
    result, seen = run(request, sam, {"q1": "satisfied", "q2": "satisfied"})
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.dropped_edit_ids == ()
    assert seen.visual_kwargs == [{}]
    assert [edit.edit_id for edit in seen.editor_requests[0].edits] == ["ed1", "ed2"]


def test_a_wrongly_satisfied_dropped_requirement_still_marks_the_result() -> None:
    # The verifier may misread the unchanged source as satisfying the dropped requirement. The
    # result then reads as passed by the gate, but it carries the drop: the coordinator and the
    # label writer (tests/unit/test_out_of_region_labels.py) never name that a pass.
    request, sam = masked_request(USER_ON_A)
    result, _ = run(request, sam, {"q1": "satisfied", "q2": "satisfied"})
    assert result.dropped_edit_ids == ("ed2",)


@pytest.mark.parametrize("declared", [(), ("ed1",)])
def test_a_wrong_declared_scope_never_reaches_an_editor(declared: tuple[str, ...]) -> None:
    request, sam = masked_request(USER_ON_A, dropped=declared)
    result, seen = run(request, sam, {"q1": "satisfied", "q2": "violated"})
    assert seen.editor_requests == []
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.reason_codes == ("out_of_region_scope_mismatch",)


def test_the_replay_identity_changes_with_the_drop_scope() -> None:
    from image_correction.correction_pipeline import _support_identity_sha256

    request, sam = masked_request(USER_ON_A)
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda _: None, sam_executor=sam, host_contact_base_fraction=None
    )
    dropped = composer.compose("e1", request).work
    kept_all = composer.compose("e2", masked_request(_mask((0, 0, 8, 8)))[0]).work
    assert dropped.support_status.value == kept_all.support_status.value
    assert _support_identity_sha256(dropped) != _support_identity_sha256(kept_all)


def test_region_drop_discovers_the_scope_and_runs_no_editor() -> None:
    request, sam = masked_request(USER_ON_A)
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda _: None, sam_executor=sam, host_contact_base_fraction=None
    )
    assert composer.region_drop(request) == ("ed2",)
    assert composer.region_drop(masked_request(_mask((0, 0, 8, 8)))[0]) == ()
    # An all-outside plan is a refusal the route answers itself: unknown, not an empty scope.
    assert composer.region_drop(masked_request(_mask((3, 3, 5, 5)))[0]) is None
    with pytest.raises(ValueError):
        composer.region_drop(masked_request(USER_ON_A, dropped=("ed2",))[0])


def test_an_intermediate_pass_defers_the_dropped_requirement_to_the_whole_check() -> None:
    from image_correction.correction_pipeline import (
        _pending_requirement_ids,
        _withheld_kwargs,
    )
    from image_correction.reference_multipass import ReferencePass, ReferencePassExecution

    request, sam = masked_request(USER_ON_A)
    _, seen = run(request, sam, {"q1": "satisfied", "q2": "violated"})
    work = seen.binding.work
    assert work.dropped_requirement_ids == ("q2",)
    assert _pending_requirement_ids(work) == frozenset({"q2"})
    assert _withheld_kwargs(work) == {"withheld_requirement_ids": ("q2",)}
    work._reference_pass = ReferencePassExecution(
        ReferencePass("pass-1", ("ed1",), (), ()),
        1,
        work.edit_request.source,
        frozenset({"q9"}),
        (),
    )
    assert _pending_requirement_ids(work) == frozenset({"q9", "q2"})
    request, sam = masked_request(_mask((0, 0, 8, 8)))
    _, seen = run(request, sam, {"q1": "satisfied", "q2": "satisfied"})
    untouched = seen.binding.work
    assert _pending_requirement_ids(untouched) == frozenset()
    assert _withheld_kwargs(untouched) == {}


def test_rounds_never_own_a_dropped_requirement_or_resend_the_dropped_edit() -> None:
    from image_correction.edit_rounds import retry_shaped, round_scope

    request, sam = masked_request(USER_ON_A)
    only_dropped, seen = run(request, sam, {"q1": "satisfied", "q2": "violated"})
    assert retry_shaped(only_dropped)
    # The violated requirement belongs to the dropped edit only: no owner, so no round.
    assert round_scope(only_dropped, seen.binding, request, 2) is None

    request, sam = masked_request(USER_ON_A)
    both, seen = run(request, sam, {"q1": "violated", "q2": "violated"})
    assert retry_shaped(both) and round_scope(both, seen.binding, request, 2) is None

    request, sam = masked_request(USER_ON_A)
    kept_only, seen = run(request, sam, {"q1": "violated", "q2": "satisfied"})
    scope = round_scope(kept_only, seen.binding, request, 2)
    assert scope is not None and scope.edit_ids == ("ed1",)


def test_without_a_drop_the_second_edit_owns_its_requirement_as_before() -> None:
    from image_correction.edit_rounds import round_scope

    request, sam = masked_request(_mask((0, 0, 8, 8)))
    result, seen = run(request, sam, {"q1": "satisfied", "q2": "violated"})
    scope = round_scope(result, seen.binding, request, 2)
    assert scope is not None and scope.edit_ids == ("ed2",)


def build_rows(
    withheld: tuple[str, ...], *, preserve_withheld: bool = False
) -> tuple[list[Any], list[VisualCompositionError]]:
    """The verification request the real builder makes for the dropped run's own inputs."""

    built: list[Any] = []
    errors: list[VisualCompositionError] = []
    replay = two_edit_plan(preserve_withheld=preserve_withheld)
    authority = review_registry(Path(__file__).resolve().parents[2], replay, source_bytes=SOURCE)[1]
    context = ReviewedVisualContext.from_reviewed_plan(
        replay, authority=authority, original_prompt=PROMPT, applicable_knowledge={}
    )

    def capture(edit_request, result, technical, kwargs):  # type: ignore[no-untyped-def]
        if preserve_withheld:
            assert {item.text for item in edit_request.preservation} == {KEPT_TEXTS[2]}
        kwargs["withheld_requirement_ids"] = withheld
        try:
            built.append(
                build_visual_verification_request(
                    context,
                    edit_request,
                    result,
                    technical,
                    reviewed_plan=replay,
                    authority=authority,
                    **kwargs,
                )
            )
        except VisualCompositionError as error:
            errors.append(error)

    request, sam = masked_request(USER_ON_A, preserve_withheld=preserve_withheld)
    run(request, sam, {"q1": "satisfied", "q2": "violated"}, on_visual=capture)
    return built, errors


def test_the_verification_request_carries_the_dropped_requirement_from_the_bound_plan() -> None:
    built, errors = build_rows(("q2",))
    assert not errors
    (visual,) = built
    rows = {item.requirement_id: item for item in visual.requirements}
    assert list(rows) == ["q1", "q2"]
    assert rows["q2"].text == "Fix the second item."
    assert rows["q2"].mandatory and rows["q2"].applicable
    # The region summary and the preservation goals stay the editor's own (the kept edit).
    assert set(visual.region_scope_summary) == {"r-a"}
    assert {item.text for item in visual.preservation_goals} == {KEPT_TEXTS[2]}


def test_verification_keeps_a_bound_goal_withheld_from_the_editor() -> None:
    built, errors = build_rows(("q2",), preserve_withheld=True)
    assert not errors
    (visual,) = built
    assert {item.text for item in visual.preservation_goals} == {KEPT_TEXTS[2], DROPPED_TEXTS[1]}
    assert all(item.mandatory for item in visual.preservation_goals)


def test_without_the_withheld_rows_the_builder_refuses_the_kind_map() -> None:
    built, errors = build_rows(())
    assert not built
    assert [error.code for error in errors] == ["visual_requirement_kind_mismatch"]


@pytest.mark.parametrize("withheld", [("q1",), ("q2", "q2"), ("q9",)])
def test_the_builder_refuses_withheld_ids_that_are_not_exactly_the_omitted_ones(
    withheld: tuple[str, ...],
) -> None:
    built, errors = build_rows(withheld)
    assert not built
    assert [error.code for error in errors] == ["visual_requirement_kind_mismatch"]
