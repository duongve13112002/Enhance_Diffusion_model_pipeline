"""CPU-only tests for the one-round correction state machine."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.contracts import ImageSize
from image_correction.correction_pipeline import (
    SOURCE_GEOMETRY_UNSUPPORTED,
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineReplayRecord,
    PipelineStage,
    PipelineStatus,
    ReplayDisposition,
    SourceGeometryBounds,
    SupportStatus,
    route_capability_preflight,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationBinding,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.evaluation_replay import (
    ReplayExpectations,
    canonical_plan_sha256,
    import_reviewed_plan_replay,
)
from image_correction.result_gate import apply_result_gate
from image_correction.technical_verifier import (
    TechnicalCheck,
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationReport,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)

PROMPT = "a person wearing a red cap"
PROMPT_SHA256 = hashlib.sha256(PROMPT.encode()).hexdigest()
CONFIG_SHA256 = "c" * 64
SOURCE_BYTES = b"source-image-bytes"
SOURCE_SHA256 = hashlib.sha256(SOURCE_BYTES).hexdigest()
CANDIDATE_BYTES = b"raw-provider-candidate"
CANDIDATE_SHA256 = hashlib.sha256(CANDIDATE_BYTES).hexdigest()


def audit_context() -> AuditPlanValidationContext:
    return AuditPlanValidationContext.model_validate(
        {
            "original_prompt": PROMPT,
            "user_selection_sources": {},
            "approved_standard_sources": {},
            "system_default_sources": {},
            "knowledge_candidate_ids": [],
            "reference_ids": [],
            "reference_requirement_allowlist": {},
            "policy": {},
        }
    )


def edit_plan_payload() -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "attribute",
                "text": "The person wears a red cap.",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "wearing a red cap",
                },
                "depends_on": [],
                "status": "violated",
                "evidence": "The visible cap is blue.",
                "observation_type": "visible",
            }
        ],
        "entities": [
            {
                "id": "e1",
                "description": "The visible person.",
                "visibility": "visible",
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "r1",
                "kind": "existing",
                "target_entity_ids": ["e1"],
                "sam_text": "cap",
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Select the visible cap.",
            }
        ],
        "edits": [
            {
                "id": "ed1",
                "requirement_ids": ["q1"],
                "operation": "attribute",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "reference_ids": [],
                "change_instruction": "Change the visible cap from blue to red.",
                "preserve_content": ["The person, face, pose and background."],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "The violated cap-color requirement is bound to one edit.",
    }


def no_op_plan_payload() -> dict[str, object]:
    payload = edit_plan_payload()
    requirement = payload["requirements"][0]  # type: ignore[index]
    requirement["status"] = "satisfied"
    requirement["evidence"] = "The visible cap is red."
    payload["entities"] = []
    payload["regions"] = []
    payload["edits"] = []
    payload["recommendation"] = "unchanged"
    payload["coverage_notes"] = "The requirement is already satisfied."
    return payload


def review_plan_payload() -> dict[str, object]:
    payload = no_op_plan_payload()
    requirement = payload["requirements"][0]  # type: ignore[index]
    requirement["status"] = "unverifiable"
    requirement["observation_type"] = "too_small"
    payload["recommendation"] = "review"
    payload["open_questions"] = ["The cap detail is too small to verify."]
    return payload


def reviewed_plan(
    plan_payload: dict[str, object] | None = None,
    *,
    config_sha256: str = CONFIG_SHA256,
):
    payload = plan_payload or edit_plan_payload()
    validated = AuditPlan.validate_payload(payload, context=audit_context())
    artifact = {
        "plan": payload,
        "provenance": {
            "replay_id": "replay-1",
            "plan_id": "plan-1",
            "evidence_source": "qwen_live",
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen3.5-2b",
            "prompt_revision": "V06",
            "prompt_sha256": PROMPT_SHA256,
            "source_sha256": SOURCE_SHA256,
            "config_sha256": config_sha256,
            "plan_sha256": canonical_plan_sha256(validated),
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }
    return import_reviewed_plan_replay(
        artifact,
        context=audit_context(),
        expected=ReplayExpectations(
            evidence_source="qwen_live",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=PROMPT_SHA256,
            source_sha256=SOURCE_SHA256,
            config_sha256=config_sha256,
        ),
    )


def image_payload(image_id: str, role: ImageRole, data: bytes) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=4, height=3),
            byte_count=len(data),
        ),
        data=data,
    )


def capabilities() -> EditorCapabilities:
    return EditorCapabilities(
        reference_manifest_required=False,
        capability_id="capability-1",
        backend_id="backend-1",
        provider_id="provider-1",
        model_id="model-1",
        model_revision="model-revision-1",
        runtime_revision="runtime-revision-1",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
    )


def edit_request(replay=None) -> EditRequest:
    replay = replay or reviewed_plan()
    source = image_payload("source-image", ImageRole.SOURCE, SOURCE_BYTES)
    return EditRequest(
        request_id="request-1",
        plan_id=replay.provenance.plan_id,
        plan_sha256=replay.provenance.plan_sha256,
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id="q1",
                text="The person wears a red cap.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id="preserve-1",
                text="The person, face, pose and background.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id="r1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("q1",),
                edit_ids=("ed1",),
                source_sha256=SOURCE_SHA256,
                description="Only the visible cap.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id="ed1",
                requirement_ids=("q1",),
                region_ids=("r1",),
                reference_ids=(),
                preservation_ids=("preserve-1",),
                change_instruction="Change the visible cap from blue to red.",
            ),
        ),
        selected_mask_transport=MaskTransport.NONE,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=capabilities(),
    )


REQUIREMENTS = (FrozenRequirement(requirement_id="q1", mandatory=True),)
PRESERVATIONS = (FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),)


def pipeline_input(
    *,
    replay=None,
    request: EditRequest | None = None,
    support_status: SupportStatus = SupportStatus.READY,
    support_reason_code: str | None = None,
    deadline: float | None = None,
) -> CorrectionPipelineInput:
    replay = replay or reviewed_plan()
    if request is None and replay.plan.recommendation.value == "edit":
        request = edit_request(replay)
    return CorrectionPipelineInput(
        job_id="job-1",
        reviewed_plan=replay,
        config_sha256=replay.provenance.config_sha256,
        support_status=support_status,
        support_reason_code=support_reason_code,
        edit_request=request,
        requirements=REQUIREMENTS,
        preservation_goals=PRESERVATIONS if request is not None else (),
        deadline_monotonic=deadline,
        requested_preservation_mode="semantic",
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
    )


def editor_result(status: EditorResultStatus = EditorResultStatus.COMPLETED) -> EditorResult:
    if status is not EditorResultStatus.COMPLETED:
        return EditorResult(
            request_id="request-1",
            capability_id="capability-1",
            status=status,
            reason_codes=("provider_status",),
        )
    candidate = image_payload("candidate-1", ImageRole.CANDIDATE, CANDIDATE_BYTES)
    return EditorResult(
        request_id="request-1",
        capability_id="capability-1",
        status=status,
        candidate=candidate,
        provenance=RawCandidateProvenance(
            provenance_id="provenance-1",
            request_id="request-1",
            capability_id="capability-1",
            raw_candidate_image_id="candidate-1",
            raw_candidate_sha256=CANDIDATE_SHA256,
            raw_candidate_byte_count=len(CANDIDATE_BYTES),
            raw_candidate_retained=True,
        ),
    )


def technical_report(outcome: TechnicalOutcome = TechnicalOutcome.PASSED):
    status = (
        TechnicalCheckStatus.PASSED
        if outcome is TechnicalOutcome.PASSED
        else TechnicalCheckStatus.FAILED
    )
    return TechnicalVerificationReport(
        outcome=outcome,
        source_sha256=SOURCE_SHA256,
        candidate_sha256=CANDIDATE_SHA256,
        candidate_media_type="image/png",
        candidate_width=4,
        candidate_height=3,
        candidate_mode="RGB",
        checks=tuple(
            TechnicalCheck(check_id=check_id, status=status, reason="Injected test evidence.")
            for check_id in TechnicalCheckId
        ),
    )


def visual_report() -> VerificationReport:
    payload = VerificationPayload.validate_payload(
        {
            "schema_version": "0.5",
            "stage": "verify",
            "checks": [
                {
                    "requirement_id": "q1",
                    "status": "satisfied",
                    "evidence": "The candidate contains the requested red cap.",
                }
            ],
            "preservation_checks": [
                {
                    "preservation_id": "preserve-1",
                    "status": "passed",
                    "evidence": "The face, pose and background remain stable.",
                }
            ],
            "new_issues": [],
            "uncertainties": [],
            "recommendation": "accept",
        },
        context=VerificationValidationContext(
            requirements=REQUIREMENTS,
            preservation_goals=PRESERVATIONS,
        ),
    )
    return VerificationReport(
        payload=payload,
        provenance=VerificationProvenance(
            independence_scope="model",
            verifier_provider_id="gemini",
            verifier_model_id="judge-model",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            evidence_source="live_service",
            prompt_revision="V06",
            prompt_sha256=PROMPT_SHA256,
            source_sha256=SOURCE_SHA256,
            candidate_sha256=CANDIDATE_SHA256,
        ),
    )


def test_full_flow_calls_each_dependency_once_and_retains_raw_candidate() -> None:
    calls: list[str] = []

    def preflight(_request: EditRequest) -> tuple[str, ...]:
        calls.append("preflight")
        return ()

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        calls.append("editor")
        return editor_result()

    def technical(_request: EditRequest, _result: EditorResult):
        calls.append("technical")
        return technical_report()

    def visual(_request: EditRequest, _result: EditorResult, _technical):
        calls.append("visual")
        return visual_report()

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=technical,
        visual_verifier=visual,
        capability_preflight=preflight,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.terminal_stage is PipelineStage.RESULT_GATE
    assert calls == ["preflight", "editor", "technical", "visual"]
    assert result.editor_result is not None
    assert result.editor_result.candidate is not None
    assert result.editor_result.candidate.data is CANDIDATE_BYTES
    assert result.final_decision is not None


@pytest.mark.parametrize(
    ("plan_payload", "support_status", "reason", "expected"),
    [
        (no_op_plan_payload(), SupportStatus.READY, None, PipelineStatus.NO_OP),
        (review_plan_payload(), SupportStatus.READY, None, PipelineStatus.NEEDS_REVIEW),
        (
            edit_plan_payload(),
            SupportStatus.CONFLICT,
            "protected_overlap",
            PipelineStatus.NEEDS_REVIEW,
        ),
        (
            edit_plan_payload(),
            SupportStatus.UNSUPPORTED,
            "support_unavailable",
            PipelineStatus.UNSUPPORTED,
        ),
    ],
)
def test_pre_editor_stop_paths_never_call_heavy_dependencies(
    plan_payload: dict[str, object],
    support_status: SupportStatus,
    reason: str | None,
    expected: PipelineStatus,
) -> None:
    replay = reviewed_plan(plan_payload)
    called = False

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal called
        called = True
        return editor_result()

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(
        pipeline_input(
            replay=replay,
            request=(edit_request(replay) if replay.plan.recommendation.value == "edit" else None),
            support_status=support_status,
            support_reason_code=reason,
        )
    )

    assert result.status is expected
    assert not called


def test_capability_preflight_rejects_before_compile_or_editor() -> None:
    editor_calls = 0

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal editor_calls
        editor_calls += 1
        return editor_result()

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        capability_preflight=lambda _request: ("runtime_unavailable",),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert editor_calls == 0


@pytest.mark.parametrize(
    ("editor_status", "expected"),
    [
        (EditorResultStatus.UNSUPPORTED, PipelineStatus.UNSUPPORTED),
        (EditorResultStatus.FAILED, PipelineStatus.FAILED),
        (EditorResultStatus.PROVIDER_BLOCKED, PipelineStatus.FAILED),
        (EditorResultStatus.CANCELLED, PipelineStatus.CANCELLED),
        (EditorResultStatus.TIMED_OUT, PipelineStatus.TIMED_OUT),
    ],
)
def test_provider_terminal_statuses_remain_distinct(
    editor_status: EditorResultStatus,
    expected: PipelineStatus,
) -> None:
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(editor_status),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is expected
    assert result.technical_report is None


def test_cancellation_deadline_and_editor_timeout_are_terminal_without_retry() -> None:
    calls = 0

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal calls
        calls += 1
        raise TimeoutError

    cancelled = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        cancel_requested=lambda: True,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    expired = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        monotonic=lambda: 5.0,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input(deadline=5.0))
    timed_out = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert cancelled.status is PipelineStatus.CANCELLED
    assert expired.status is PipelineStatus.TIMED_OUT
    assert timed_out.status is PipelineStatus.TIMED_OUT
    assert calls == 1


def test_stale_edit_request_binding_fails_without_editor_execution() -> None:
    request = edit_request().model_copy(update={"plan_sha256": "f" * 64})
    calls = 0

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal calls
        calls += 1
        return editor_result()

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input(request=request))

    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("edit_request_plan_mismatch",)
    assert calls == 0


def test_preservation_text_cannot_expand_beyond_the_reviewed_plan() -> None:
    original = edit_request()
    changed = original.model_copy(
        update={
            "preservation": (
                original.preservation[0].model_copy(
                    update={"text": "Preserve a newly invented protected area."}
                ),
            )
        }
    )
    calls = 0

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal calls
        calls += 1
        return editor_result()

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input(request=changed))

    assert result.reason_codes == ("edit_request_preservation_text_mismatch",)
    assert calls == 0


def test_technical_failure_skips_visual_and_reaches_application_gate() -> None:
    visual_calls = 0

    def visual(_request: EditRequest, _result: EditorResult, _technical):
        nonlocal visual_calls
        visual_calls += 1
        return visual_report()

    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(TechnicalOutcome.FAILED),
        visual_verifier=visual,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("technical_verification_failed",)
    assert visual_calls == 0


def test_exact_replay_hits_and_config_change_invalidates_before_editor() -> None:
    calls = 0

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal calls
        calls += 1
        return editor_result()

    pipeline = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    first = pipeline.run(pipeline_input())
    record = PipelineReplayRecord(key=first.replay_key, result=first)
    hit = pipeline.run(pipeline_input(), replay=record)

    changed_replay = reviewed_plan(config_sha256="d" * 64)
    changed_request = edit_request(changed_replay)
    invalidated = pipeline.run(
        pipeline_input(replay=changed_replay, request=changed_request),
        replay=record,
    )

    assert hit.replay_disposition is ReplayDisposition.HIT
    assert invalidated.replay_disposition is ReplayDisposition.INVALIDATED
    assert calls == 2


def test_compiler_template_change_invalidates_replay_key() -> None:
    first_pipeline = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    first = first_pipeline.run(pipeline_input())
    record = PipelineReplayRecord(key=first.replay_key, result=first)
    calls = 0

    def changed_compiler(request: EditRequest):
        compiled = compile_edit_instruction(request)
        return replace(compiled, template_sha256="f" * 64)

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        nonlocal calls
        calls += 1
        return editor_result()

    changed = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        compiler=changed_compiler,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input(), replay=record)

    assert changed.replay_disposition is ReplayDisposition.INVALIDATED
    assert calls == 1


def test_invalid_injected_outputs_fail_closed_without_exposing_exception_text() -> None:
    invalid_compiler = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        compiler=lambda _request: object(),  # type: ignore[arg-type,return-value]
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    invalid_control = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        cancel_requested=lambda: 1,  # type: ignore[arg-type,return-value]
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    invalid_gate = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        result_gate=lambda _gate_input: object(),  # type: ignore[arg-type,return-value]
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert invalid_compiler.reason_codes == ("compiled_instruction_invalid",)
    assert invalid_control.reason_codes == ("execution_control_failed",)
    assert invalid_gate.reason_codes == ("result_gate_output_invalid",)


@pytest.mark.parametrize(
    ("bounds", "admitted"),
    [
        (None, True),
        (SourceGeometryBounds(min_side=1, max_side=4, max_pixels=12, size_multiple=1), True),
        (SourceGeometryBounds(min_side=1, max_side=3, max_pixels=12, size_multiple=1), False),
        (SourceGeometryBounds(min_side=1, max_side=4, max_pixels=11, size_multiple=1), False),
        (SourceGeometryBounds(min_side=1, max_side=4, max_pixels=12, size_multiple=2), False),
        (SourceGeometryBounds(min_side=4, max_side=8, max_pixels=64, size_multiple=1), False),
    ],
)
def test_route_geometry_preflight_rejects_out_of_envelope_source_before_editor(
    bounds: SourceGeometryBounds | None, admitted: bool
) -> None:
    calls: list[str] = []

    def editor(_request: EditRequest, _instruction) -> EditorResult:
        calls.append("editor")
        return editor_result()

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        capability_preflight=route_capability_preflight(bounds),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    if admitted:
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
        assert calls == ["editor"]
    else:
        assert result.status is PipelineStatus.UNSUPPORTED
        assert result.terminal_stage is PipelineStage.PREFLIGHT
        assert result.reason_codes == (SOURCE_GEOMETRY_UNSUPPORTED,)
        assert result.editor_result is None
        assert calls == []


@pytest.mark.parametrize(
    "values",
    [
        (0, 8, 64, 1),
        (8, 4, 64, 1),
        (8, 16, 63, 1),
        (1, 8, 64, 0),
        (True, 8, 64, 1),
    ],
)
def test_route_geometry_bounds_reject_invalid_or_contradictory_values(
    values: tuple[int, int, int, int],
) -> None:
    min_side, max_side, max_pixels, size_multiple = values
    with pytest.raises(ValueError):
        SourceGeometryBounds(
            min_side=min_side,
            max_side=max_side,
            max_pixels=max_pixels,
            size_multiple=size_multiple,
        )
    with pytest.raises(TypeError):
        route_capability_preflight(values)  # type: ignore[arg-type]


def _structure_report(source_count: int, candidate_count: int) -> VerificationReport:
    from test_global_structure import comparison

    report = visual_report()
    evidence = comparison(
        objects=[
            {
                "object_id": "person-1",
                "description": "Protected person",
                "source_count": source_count,
                "candidate_count": candidate_count,
            }
        ]
    )
    return report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": evidence})}
    )


def _whole_verification(
    report: VerificationReport, *, global_region: bool, gate_inputs: list | None = None
):
    first = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        capability_preflight=lambda _request: (),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    assert first.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    request = edit_request()
    if global_region:
        request = request.model_copy(
            update={
                "regions": (
                    request.regions[0].model_copy(
                        update={"support_kind": RegionSupportKind.GLOBAL}
                    ),
                )
            }
        )
    work = pipeline_input(request=request)

    def gate(gate_input):
        if gate_inputs is not None:
            gate_inputs.append(gate_input)
        return apply_result_gate(gate_input)

    pipeline = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical, **_kwargs: report,
        capability_preflight=lambda _request: (),
        preservation=NATIVE_ONLY_PRESERVATION,
        result_gate=gate,
    )
    return pipeline.verify_multipass_whole(work, first, ())


@pytest.mark.parametrize("cancelled", [False, True])
def test_a_whole_verifier_stopped_by_a_cancellation_is_a_cancelled_result(cancelled: bool) -> None:
    """A verifier error stays a review unless the job was cancelled during the call."""

    stop = False

    def stopped(*_args, **_kwargs) -> VerificationReport:
        nonlocal stop
        stop = cancelled
        raise RuntimeError("verifier stopped")

    def pipeline(visual) -> CorrectionPipeline:
        return CorrectionPipeline(
            editor=lambda _request, _instruction: editor_result(),
            technical_verifier=lambda _request, _result: technical_report(),
            visual_verifier=visual,
            capability_preflight=lambda _request: (),
            cancel_requested=lambda: stop,
            preservation=NATIVE_ONLY_PRESERVATION,
        )

    first = pipeline(lambda _request, _result, _technical: visual_report()).run(pipeline_input())
    assert first.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    result = pipeline(stopped).verify_multipass_whole(pipeline_input(), first, ())
    if cancelled:
        assert result.status is PipelineStatus.CANCELLED
        assert result.reason_codes == ("cancellation_requested",)
    else:
        assert result.status is PipelineStatus.NEEDS_REVIEW
        assert result.reason_codes == ("multipass_whole_verification_failed",)
    assert result.visual_report is None


@pytest.mark.parametrize("global_region", [False, True])
def test_multipass_whole_never_ignores_a_reported_structure_change(global_region: bool) -> None:
    """A structural comparison that reports a change blocks the whole-request pass."""

    changed = _whole_verification(_structure_report(2, 1), global_region=global_region)
    assert changed.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert changed.final_decision is not None
    assert "global_structure_object_lost" in changed.final_decision.reason_codes
    unchanged = _whole_verification(_structure_report(1, 1), global_region=global_region)
    assert unchanged.status is PipelineStatus.PASSED_AUTOMATED_CHECKS


@pytest.mark.parametrize("global_region", [False, True])
def test_multipass_whole_gate_requires_structure_when_the_verifier_was_asked(
    global_region: bool,
) -> None:
    gate_inputs: list = []
    result = _whole_verification(
        visual_report(), global_region=global_region, gate_inputs=gate_inputs
    )
    assert [item.require_global_structure for item in gate_inputs] == [global_region]
    # No comparison for a global region is unverified, never an automatic pass.
    assert (result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS) is not global_region


def test_whole_request_structure_requirement_follows_the_verification_scope() -> None:
    from image_correction.correction_pipeline import _requires_global_structure

    visible = edit_request()
    glob = visible.regions[0].model_copy(update={"support_kind": RegionSupportKind.GLOBAL})
    # No whole-request regions: the request regions are the scope.
    assert not _requires_global_structure(visible, None)
    assert _requires_global_structure(visible.model_copy(update={"regions": (glob,)}), None)
    # Whole-request regions replace the request regions, exactly as the verifier receives them.
    assert _requires_global_structure(visible, (glob,))
    assert not _requires_global_structure(visible.model_copy(update={"regions": (glob,)}), ())


def test_single_pass_visual_verifier_receives_deadline_monotonic_and_omits_when_none() -> None:
    seen_deadlines: list[float | None] = []

    def visual(_request, _result, _technical, **kwargs):
        seen_deadlines.append(kwargs.get("deadline_monotonic"))
        return visual_report()

    pipeline = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=visual,
        preservation=NATIVE_ONLY_PRESERVATION,
        monotonic=lambda: 100.0,
    )
    with_deadline = pipeline.run(pipeline_input(deadline=250.0))
    without_deadline = pipeline.run(pipeline_input(deadline=None))

    assert with_deadline.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert without_deadline.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert seen_deadlines == [250.0, None]


def test_single_pass_composite_visual_verifier_receives_deadline_monotonic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    from PIL import Image

    from image_correction.correction_pipeline import CompositeRecord
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        CompositeProvenance,
        PreservationStrategy,
    )

    seen_deadlines: list[float | None] = []

    def visual(_request, _result, _technical, **kwargs):
        seen_deadlines.append(kwargs.get("deadline_monotonic"))
        report = visual_report()
        return report.model_copy(
            update={"provenance": report.provenance.model_copy(update={"source_sha256": src_sha})}
        )

    src_buf = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(src_buf, format="PNG")
    src_png = src_buf.getvalue()
    mask_img = Image.new("L", (4, 3), 0)
    mask_img.putpixel((0, 0), 255)
    mask_buf = io.BytesIO()
    mask_img.save(mask_buf, format="PNG")
    mask_png = mask_buf.getvalue()
    src_sha = hashlib.sha256(src_png).hexdigest()

    validated = AuditPlan.validate_payload(edit_plan_payload(), context=audit_context())
    artifact = {
        "plan": edit_plan_payload(),
        "provenance": {
            "replay_id": "replay-1",
            "plan_id": "plan-1",
            "evidence_source": "qwen_live",
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen3.5-2b",
            "prompt_revision": "V06",
            "prompt_sha256": PROMPT_SHA256,
            "source_sha256": src_sha,
            "config_sha256": CONFIG_SHA256,
            "plan_sha256": canonical_plan_sha256(validated),
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }
    replay = import_reviewed_plan_replay(
        artifact,
        context=audit_context(),
        expected=ReplayExpectations(
            evidence_source="qwen_live",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=PROMPT_SHA256,
            source_sha256=src_sha,
            config_sha256=CONFIG_SHA256,
        ),
    )
    base_req = edit_request(replay)
    req = base_req.model_copy(
        update={
            "source": image_payload("source-image", ImageRole.SOURCE, src_png),
            "regions": tuple(
                r.model_copy(update={"source_sha256": src_sha}) for r in base_req.regions
            ),
            "preservation_mode": PreservationMode.SEMANTIC,
        }
    )
    ed = editor_result()
    assert ed.candidate is not None
    tech = technical_report().model_copy(update={"source_sha256": src_sha})
    mask_sha = hashlib.sha256(mask_png).hexdigest()
    strategy = PreservationStrategy(
        mask_dilation_px=0,
        max_resolution=None,
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=1024 * 1024,
        max_image_pixels=64,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_scope="all",
    )
    total_pixels = ed.candidate.descriptor.size.width * ed.candidate.descriptor.size.height
    provenance = CompositeProvenance(
        outcome="composited",
        source_sha256=req.source.descriptor.sha256,
        support_mask_sha256=mask_sha,
        raw_candidate_sha256=ed.candidate.descriptor.sha256,
        final_sha256=ed.candidate.descriptor.sha256,
        final_byte_count=ed.candidate.descriptor.byte_count,
        width=ed.candidate.descriptor.size.width,
        height=ed.candidate.descriptor.size.height,
        decoder="pillow",
        source_decoded_mode="RGB",
        candidate_decoded_mode="RGB",
        final_decoded_mode="RGB",
        color_chunks=(),
        color_signature_sha256="0" * 64,
        source_resample="bicubic",
        inner_feather_px=0,
        png_compress_level=6,
        support_pixels=1,
        outside_pixels=total_pixels - 1,
        feather_band_pixels=0,
        inside_changed_pixels=0,
        raw_outside_changed_pixels=0,
    )
    composite = CompositeRecord(
        final=ed.candidate,
        provenance=provenance,
        raw_technical_report=tech,
        support_mask_png=mask_png,
    )
    pipeline = CorrectionPipeline(
        editor=lambda _request, _instruction: ed,
        technical_verifier=lambda _request, _result: tech,
        visual_verifier=visual,
        preservation=strategy,
        monotonic=lambda: 100.0,
    )
    monkeypatch.setattr(
        pipeline,
        "_build_composite",
        lambda *_args, **_kwargs: composite,
    )
    monkeypatch.setattr(
        pipeline,
        "_verify_composite_final",
        lambda *_args, **_kwargs: tech,
    )
    work = pipeline_input(replay=replay, request=req, deadline=300.0).model_copy(
        update={
            "preservation_strategy": PreservationStrategyName.DETERMINISTIC_COMPOSITE,
            "diagnostic_support_mask_png": mask_png,
        }
    )
    res = pipeline.run(work)
    assert res.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert seen_deadlines == [300.0]


def _composite_geometry_pipeline_work(
    width: int,
    height: int,
    *,
    mask_box: tuple[int, int, int, int],
    protected_box: tuple[int, int, int, int] | None = None,
) -> tuple[CorrectionPipelineInput, bytes, bytes]:
    import io

    from PIL import Image

    src_buf = io.BytesIO()
    src_img = Image.new("RGB", (width, height), (18, 28, 38))
    src_img.paste((90, 130, 170), (0, 0, width // 2, height // 2))
    src_img.save(src_buf, format="PNG")
    src_png = src_buf.getvalue()
    src_sha = hashlib.sha256(src_png).hexdigest()

    mask_img = Image.new("L", (width, height), 0)
    mask_img.paste(255, mask_box)
    mask_buf = io.BytesIO()
    mask_img.save(mask_buf, format="PNG")
    mask_png = mask_buf.getvalue()

    protected_png: bytes | None = None
    if protected_box is not None:
        prot_img = Image.new("L", (width, height), 0)
        prot_img.paste(255, protected_box)
        prot_buf = io.BytesIO()
        prot_img.save(prot_buf, format="PNG")
        protected_png = prot_buf.getvalue()

    validated = AuditPlan.validate_payload(edit_plan_payload(), context=audit_context())
    artifact = {
        "plan": edit_plan_payload(),
        "provenance": {
            "replay_id": f"replay-{width}x{height}",
            "plan_id": "plan-1",
            "evidence_source": "qwen_live",
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen3.5-2b",
            "prompt_revision": "V06",
            "prompt_sha256": PROMPT_SHA256,
            "source_sha256": src_sha,
            "config_sha256": CONFIG_SHA256,
            "plan_sha256": canonical_plan_sha256(validated),
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }
    replay = import_reviewed_plan_replay(
        artifact,
        context=audit_context(),
        expected=ReplayExpectations(
            evidence_source="qwen_live",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=PROMPT_SHA256,
            source_sha256=src_sha,
            config_sha256=CONFIG_SHA256,
        ),
    )
    base_req = edit_request(replay)
    req = base_req.model_copy(
        update={
            "source": ImagePayload(
                descriptor=ImageDescriptor(
                    image_id="source-image",
                    role=ImageRole.SOURCE,
                    sha256=src_sha,
                    media_type=ImageMediaType.PNG,
                    size=ImageSize(width=width, height=height),
                    byte_count=len(src_png),
                ),
                data=src_png,
            ),
            "regions": tuple(
                region.model_copy(update={"source_sha256": src_sha}) for region in base_req.regions
            ),
            "preservation_mode": PreservationMode.SEMANTIC,
        }
    )
    work = pipeline_input(replay=replay, request=req).model_copy(
        update={
            "preservation_strategy": PreservationStrategyName.DETERMINISTIC_COMPOSITE,
            "diagnostic_support_mask_png": mask_png,
            "protected_mask_png": protected_png,
        }
    )
    return work, src_png, mask_png


@pytest.mark.parametrize(
    ("width", "height", "max_res", "expected_sent", "edit_box", "prot_box"),
    [
        (1774, 887, None, (1536, 768), (400, 300, 600, 500), None),
        (1672, 941, None, (1536, 864), (400, 300, 600, 500), None),
        (1199, 1312, None, (1184, 1312), (400, 300, 600, 500), (360, 300, 400, 500)),
        (1000, 800, 1536, (992, 800), (400, 300, 600, 500), None),
        (1199, 1312, 1280, (1168, 1280), (400, 300, 600, 500), None),
    ],
)
def test_correction_pipeline_admits_resized_sources_under_bounds_and_preserves_c1_protection(
    width: int,
    height: int,
    max_res: int | None,
    expected_sent: tuple[int, int],
    edit_box: tuple[int, int, int, int],
    prot_box: tuple[int, int, int, int] | None,
) -> None:
    import io

    from PIL import Image

    from image_correction.correction_pipeline import route_size_multiple
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
    )
    from image_correction.reference_dispatch import observe_edit_dispatch
    from image_correction.technical_verifier import (
        TechnicalVerificationRequest,
        verify_raw_candidate,
    )

    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    work, _src_png, _mask_png = _composite_geometry_pipeline_work(
        width, height, mask_box=edit_box, protected_box=prot_box
    )
    strategy = PreservationStrategy(
        mask_dilation_px=2 if prot_box is not None else 0,
        max_resolution=max_res,
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=10 << 20,
        max_image_pixels=4_000_000,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_scope="all",
    )
    seen_sizes: list[tuple[int, int]] = []
    seen_hashes: list[str] = []

    def editor(req: EditRequest, _instruction) -> EditorResult:
        size = req.source.descriptor.size
        seen_sizes.append((size.width, size.height))
        seen_hashes.append(req.source.descriptor.sha256)
        observe_edit_dispatch(req.references, source_sha256=req.source.descriptor.sha256)
        assert bounds.admits(size.width, size.height)
        cand_buf = io.BytesIO()
        Image.new("RGB", (size.width, size.height), (220, 90, 40)).save(cand_buf, format="PNG")
        cand_bytes = cand_buf.getvalue()
        cand_sha = hashlib.sha256(cand_bytes).hexdigest()
        return EditorResult(
            request_id=req.request_id,
            capability_id=req.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=ImagePayload(
                descriptor=ImageDescriptor(
                    image_id="cand-1",
                    role=ImageRole.CANDIDATE,
                    sha256=cand_sha,
                    media_type=ImageMediaType.PNG,
                    size=size,
                    byte_count=len(cand_bytes),
                ),
                data=cand_bytes,
            ),
            provenance=RawCandidateProvenance(
                provenance_id="prov-1",
                request_id=req.request_id,
                capability_id=req.capabilities.capability_id,
                raw_candidate_image_id="cand-1",
                raw_candidate_sha256=cand_sha,
                raw_candidate_byte_count=len(cand_bytes),
                raw_candidate_retained=True,
            ),
        )

    def technical(
        req: EditRequest,
        res: EditorResult,
        *,
        final_candidate: ImagePayload | None = None,
        composite_support_mask_png: bytes | None = None,
        raw_support_mask_png: bytes | None = None,
        **_kwargs,
    ):
        target = final_candidate or res.candidate
        assert target is not None
        mask = (
            composite_support_mask_png
            if final_candidate is not None
            else (raw_support_mask_png or work.diagnostic_support_mask_png)
        )
        return verify_raw_candidate(
            TechnicalVerificationRequest(
                source_bytes=req.source.data,
                candidate_bytes=target.data,
                expected_source_sha256=req.source.descriptor.sha256,
                claimed_candidate_sha256=target.descriptor.sha256,
                claimed_candidate_media_type="image/png",
                expected_width=req.source.descriptor.size.width,
                expected_height=req.source.descriptor.size.height,
                max_candidate_bytes=10 << 20,
                max_image_pixels=4_000_000,
                support_mask_png=mask,
                protected_mask_png=(
                    work.protected_mask_png if final_candidate is not None else None
                ),
                global_edit=False,
                outside_support_mode="gate" if final_candidate is not None else "report",
                pixel_change_threshold=0,
                max_outside_support_change_ratio=0.0 if final_candidate is not None else 1.0,
                max_protected_change_ratio=0.0,
            )
        )

    def visual(_req: EditRequest, _res: EditorResult, tech, **_kwargs):
        return visual_report().model_copy(
            update={
                "provenance": visual_report().provenance.model_copy(
                    update={
                        "source_sha256": work.reviewed_plan.provenance.source_sha256,
                        "candidate_sha256": tech.candidate_sha256,
                    }
                )
            }
        )

    # Also verify passing source_geometry omits needing explicit size_multiple.
    kwargs: dict[str, object] = (
        {"source_geometry": bounds}
        if max_res is None and prot_box is None
        else {"size_multiple": route_size_multiple(bounds)}
    )
    pipeline = CorrectionPipeline(
        editor=editor,
        technical_verifier=technical,
        visual_verifier=visual,
        capability_preflight=route_capability_preflight(bounds),
        preservation=strategy,
        **kwargs,  # type: ignore[arg-type]
    )
    result = pipeline.run(work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert seen_sizes == [expected_sent]
    assert result.sent_resize is not None
    assert (result.sent_resize.sent_width, result.sent_resize.sent_height) == expected_sent
    (receipt,) = result.editor_receipts
    assert receipt.source_sha256 == seen_hashes[0]
    assert receipt.source_original_sha256 == hashlib.sha256(_src_png).hexdigest()
    assert receipt.source_original_sha256 != receipt.source_sha256
    assert result.composite is not None
    assert result.composite.final.descriptor.size == ImageSize(width=width, height=height)
    assert result.composite.provenance.max_pixels == bounds.max_pixels
    assert result.technical_report is not None
    assert result.technical_report.pixel_metrics is not None
    assert result.technical_report.pixel_metrics.outside_support_changed_pixels == 0
    if prot_box is not None:
        assert result.composite.provenance.dilation_clip_sha256 is not None
        assert result.technical_report.pixel_metrics.protected_changed_pixels == 0


def test_correction_pipeline_still_refuses_too_small_or_conflicting_geometry() -> None:
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        CompositeCode,
        PreservationStrategy,
    )

    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    strategy = PreservationStrategy(
        mask_dilation_px=0,
        max_resolution=None,
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=10 << 20,
        max_image_pixels=4_000_000,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_scope="all",
    )
    calls = 0

    def unreachable_editor(_req: EditRequest, _instruction) -> EditorResult:
        nonlocal calls
        calls += 1
        return editor_result()

    pipeline = CorrectionPipeline(
        editor=unreachable_editor,
        technical_verifier=lambda _r, _res: technical_report(),
        visual_verifier=lambda _r, _res, _tech: visual_report(),
        capability_preflight=route_capability_preflight(bounds),
        preservation=strategy,
    )
    below_min_side, _, _ = _composite_geometry_pipeline_work(32, 32, mask_box=(4, 4, 24, 24))
    res_small = pipeline.run(below_min_side)
    assert res_small.status is PipelineStatus.UNSUPPORTED
    assert res_small.terminal_stage is PipelineStage.PREFLIGHT
    assert res_small.reason_codes == (SOURCE_GEOMETRY_UNSUPPORTED,)

    below_multiple, _, _ = _composite_geometry_pipeline_work(12, 100, mask_box=(2, 10, 10, 80))
    res_tiny = pipeline.run(below_multiple)
    assert res_tiny.status is PipelineStatus.UNSUPPORTED
    assert res_tiny.terminal_stage is PipelineStage.PREFLIGHT
    assert res_tiny.reason_codes == (CompositeCode.RESOLUTION_UNSUPPORTED.value,)
    assert calls == 0

    with pytest.raises(ValueError, match="conflict"):
        CorrectionPipeline(
            editor=unreachable_editor,
            technical_verifier=lambda _r, _res: technical_report(),
            visual_verifier=lambda _r, _res, _tech: visual_report(),
            capability_preflight=route_capability_preflight(bounds),
            source_geometry=SourceGeometryBounds(
                min_side=64, max_side=1280, max_pixels=1_572_864, size_multiple=16
            ),
            preservation=strategy,
        )


def test_contract_editor_adapter_and_pipeline_wire_glossary_and_preserve_none(
    project_tmp,  # type: ignore[no-untyped-def]
) -> None:
    """Decision 980 / R-250 / R-261: adapt_contract_editor binds configured glossary."""

    import functools

    from image_correction.correction_composition import adapt_contract_editor
    from image_correction.csv_glossary import load_csv_glossary
    from image_correction.edit_compiler import CompiledEditorInstruction, compile_edit_instruction

    csv_path = project_tmp / "vietnamese_english.csv"
    csv_path.write_text(
        "Trường kỷ (tràng kỷ),traditional Vietnamese wooden settee\nTre,bamboo\n",
        encoding="utf-8",
    )
    glossary = load_csv_glossary(
        csv_path,
        source_column=None,
        target_column=None,
        render_mode="replace",
        split_parenthetical_aliases=True,
        diacritic_fold_min_words=2,
    )
    viet_prompt = "Replace the bench with a Trường kỷ beside Tre."

    payload = edit_plan_payload()
    edits_list = list(payload["edits"])  # type: ignore[arg-type]
    edits_list[0] = {**edits_list[0], "change_instruction": viet_prompt}
    payload["edits"] = edits_list
    replay = reviewed_plan(payload)
    base_req = edit_request(replay)
    req = base_req.model_copy(
        update={
            "edits": tuple(
                edit.model_copy(update={"change_instruction": viet_prompt}) if idx == 0 else edit
                for idx, edit in enumerate(base_req.edits)
            )
        }
    )
    work = pipeline_input(replay=replay, request=req)

    executed_requests: list[EditRequest] = []

    def fake_contract_edit(request: EditRequest) -> EditorResult:
        executed_requests.append(request)
        return editor_result()

    # Active non-null glossary: pipeline compiler and adapt_contract_editor agree.
    compiled_active: list[CompiledEditorInstruction] = []

    def active_compiler(request: EditRequest) -> CompiledEditorInstruction:
        compiled = compile_edit_instruction(request, glossary=glossary)
        compiled_active.append(compiled)
        return compiled

    adapter_active = adapt_contract_editor(fake_contract_edit, glossary=glossary)
    pipeline_active = CorrectionPipeline(
        editor=adapter_active,
        compiler=active_compiler,
        technical_verifier=lambda _r, _res: technical_report(),
        visual_verifier=lambda _r, _res, _tech: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    res_active = pipeline_active.run(work)
    assert res_active.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(executed_requests) == 1
    assert len(compiled_active) == 1
    assert "traditional Vietnamese wooden settee" in compiled_active[0].text
    assert "bamboo" in compiled_active[0].text
    assert "Trường kỷ" not in compiled_active[0].text

    # Mismatched un-glossaried instruction is rejected by _ContractEditorAdapter.
    with pytest.raises(ValueError, match="compiled editor instruction identity changed"):
        adapter_active(req, compile_edit_instruction(req))

    # Legacy glossary=None preserves exact legacy compiled output.
    adapter_none = adapt_contract_editor(fake_contract_edit, glossary=None)
    adapter_default = adapt_contract_editor(fake_contract_edit)
    legacy_instruction = compile_edit_instruction(req)
    assert "Trường kỷ" in legacy_instruction.text
    assert functools.partial(compile_edit_instruction, glossary=None)(req) == legacy_instruction
    assert adapter_none(req, legacy_instruction).status is EditorResultStatus.COMPLETED
    assert adapter_default(req, legacy_instruction).status is EditorResultStatus.COMPLETED
    with pytest.raises(ValueError, match="compiled editor instruction identity changed"):
        adapter_none(req, compiled_active[0])

    # Non-CompiledGlossary value fails closed.
    with pytest.raises(ValueError, match="CompiledGlossary"):
        adapt_contract_editor(fake_contract_edit, glossary="invalid")  # type: ignore[arg-type]


def test_reviewed_correction_composer_forwards_and_validates_host_contact_base_fraction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[D1] ReviewedCorrectionComposer validates host_contact_base_fraction and forwards it."""
    from test_support_assembly import _request

    import image_correction.correction_composition as composition_module
    from image_correction.correction_composition import ReviewedCorrectionComposer

    real_assemble = composition_module.assemble_correction_pipeline_input
    seen: list[object] = []

    def recording_assemble(*args: object, **kwargs: object) -> object:
        seen.append(kwargs.get("host_contact_base_fraction"))
        return real_assemble(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        composition_module, "assemble_correction_pipeline_input", recording_assemble
    )

    support_request = _request(
        kind="global",
        capabilities=edit_request(reviewed_plan(edit_plan_payload())).capabilities,
    )

    default_composer = ReviewedCorrectionComposer(
        route_resolver=lambda _cap: None, host_contact_base_fraction=None
    )
    default_composer.region_drop(support_request)
    default_composer.compose("exec-default", support_request)

    none_composer = ReviewedCorrectionComposer(
        route_resolver=lambda _cap: None,
        host_contact_base_fraction=None,
    )
    none_composer.region_drop(support_request)
    none_composer.compose("exec-none", support_request)

    override_composer = ReviewedCorrectionComposer(
        route_resolver=lambda _cap: None,
        host_contact_base_fraction=0.25,
    )
    override_composer.region_drop(support_request)
    override_composer.compose("exec-override", support_request)

    assert seen == [1.0, 1.0, 1.0, 1.0, 0.25, 0.25]

    for invalid in (0.0, 1.5, True, float("nan")):
        with pytest.raises(ValueError, match="host contact base fraction"):
            ReviewedCorrectionComposer(
                route_resolver=lambda _cap: None,
                host_contact_base_fraction=invalid,  # type: ignore[arg-type]
            )
