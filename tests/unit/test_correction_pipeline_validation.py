"""CPU tests for correction state and replay validation failure paths."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from pydantic import ValidationError
from test_correction_pipeline import (
    PRESERVATIONS,
    REQUIREMENTS,
    edit_request,
    editor_result,
    no_op_plan_payload,
    pipeline_input,
    reviewed_plan,
    technical_report,
)

from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineReplayRecord,
    PipelineStage,
    PipelineStatus,
    ReplayDisposition,
    SupportStatus,
    _compiled_instruction_problem,
    _editor_result_problem,
    _map_editor_terminal,
    _map_final_status,
    _replay_hit,
    _request_binding_problem,
    _validate_reason_codes,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import EditorResultStatus
from image_correction.result_gate import FinalResultDecision, FinalResultStatus
from image_correction.verification_contracts import FrozenRequirement


def input_values(work: CorrectionPipelineInput) -> dict[str, object]:
    return {
        "job_id": work.job_id,
        "reviewed_plan": work.reviewed_plan,
        "config_sha256": work.config_sha256,
        "support_status": work.support_status,
        "support_reason_code": work.support_reason_code,
        "edit_request": work.edit_request,
        "requirements": work.requirements,
        "preservation_goals": work.preservation_goals,
        "requested_preservation_mode": work.requested_preservation_mode,
        "preservation_strategy": work.preservation_strategy,
        "deadline_monotonic": work.deadline_monotonic,
    }


def test_pipeline_input_rejects_untrusted_or_inconsistent_frozen_state() -> None:
    work = pipeline_input()
    variants: list[tuple[dict[str, object], str]] = [
        ({"reviewed_plan": object()}, "ReviewedPlanReplay"),
        ({"edit_request": object()}, "already be validated"),
        ({"config_sha256": "f" * 64}, "config"),
        ({"support_reason_code": "unexpected"}, "non-ready"),
        (
            {
                "support_status": SupportStatus.NEEDS_REVIEW,
                "support_reason_code": None,
            },
            "non-ready",
        ),
        ({"requirements": (REQUIREMENTS[0], REQUIREMENTS[0])}, "requirement IDs"),
        (
            {"preservation_goals": (PRESERVATIONS[0], PRESERVATIONS[0])},
            "preservation IDs",
        ),
        (
            {"requirements": (FrozenRequirement(requirement_id="other", mandatory=True),)},
            "complete reviewed plan",
        ),
        (
            {"requirements": (REQUIREMENTS[0].model_copy(update={"applicable": False}),)},
            "applicability",
        ),
    ]
    for updates, message in variants:
        with pytest.raises((ValueError, ValidationError), match=message):
            CorrectionPipelineInput(**{**input_values(work), **updates})  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="finite"):
        CorrectionPipelineInput(**{**input_values(work), "deadline_monotonic": math.nan})


def no_op_result() -> tuple[CorrectionPipelineInput, CorrectionPipelineResult]:
    replay = reviewed_plan(no_op_plan_payload())
    work = pipeline_input(replay=replay, request=None)

    def unreachable(*_: object) -> object:
        raise AssertionError("no-op must not invoke dependencies")

    pipeline = CorrectionPipeline(
        editor=unreachable,  # type: ignore[arg-type]
        technical_verifier=unreachable,  # type: ignore[arg-type]
        visual_verifier=unreachable,  # type: ignore[arg-type]
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    return work, pipeline.run(work)


def result_values(result: CorrectionPipelineResult) -> dict[str, object]:
    return {
        "job_id": result.job_id,
        "status": result.status,
        "terminal_stage": result.terminal_stage,
        "reason_codes": result.reason_codes,
        "replay_key": result.replay_key,
        "replay_disposition": result.replay_disposition,
        "preservation_strategy": result.preservation_strategy,
        "compiled_instruction": result.compiled_instruction,
        "editor_result": result.editor_result,
        "technical_report": result.technical_report,
        "visual_report": result.visual_report,
        "final_decision": result.final_decision,
    }


def test_pipeline_result_and_replay_record_reject_tampered_evidence() -> None:
    _, result = no_op_result()
    for reasons, message in (
        (("duplicate", "duplicate"), "unique"),
        (("UPPERCASE",), "invalid"),
    ):
        with pytest.raises(ValidationError, match=message):
            CorrectionPipelineResult(**{**result_values(result), "reason_codes": reasons})
    with pytest.raises(ValidationError, match="compiled instruction"):
        CorrectionPipelineResult(
            **{**result_values(result), "compiled_instruction": object()}  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="CorrectionPipelineResult"):
        PipelineReplayRecord(key=result.replay_key, result=object())  # type: ignore[arg-type]
    changed_key = result.replay_key.model_copy(update={"config_sha256": "f" * 64})
    with pytest.raises(ValidationError, match="key does not match"):
        PipelineReplayRecord(key=changed_key, result=result)


def test_pipeline_rejects_wrong_public_input_and_replay_types() -> None:
    work, result = no_op_result()

    def unreachable(*_: object) -> object:
        raise AssertionError

    pipeline = CorrectionPipeline(
        editor=unreachable,  # type: ignore[arg-type]
        technical_verifier=unreachable,  # type: ignore[arg-type]
        visual_verifier=unreachable,  # type: ignore[arg-type]
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    with pytest.raises(TypeError, match="work"):
        pipeline.run(object())  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="replay"):
        pipeline.run(work, replay=object())  # type: ignore[arg-type]
    record = PipelineReplayRecord(key=result.replay_key, result=result)
    replayed = pipeline.run(work, replay=record)
    assert replayed.replay_disposition is ReplayDisposition.HIT


@pytest.mark.parametrize(
    "values",
    [
        [],
        ("ok",) * 17,
        ("duplicate", "duplicate"),
        ("UPPERCASE",),
        (1,),
    ],
)
def test_preflight_reason_codes_are_bounded_registry_ids(values: object) -> None:
    with pytest.raises(ValueError, match="reason codes"):
        _validate_reason_codes(values)
    assert _validate_reason_codes(("valid_reason",)) == ("valid_reason",)


def test_request_binding_reports_each_changed_reviewed_identity() -> None:
    work = pipeline_input()
    request = edit_request(work.reviewed_plan)
    assert _request_binding_problem(work, request) is None

    source_mismatch = request.source.model_copy(
        update={"descriptor": request.source.descriptor.model_copy(update={"sha256": "f" * 64})}
    )
    request_variants = (
        (request.model_copy(update={"plan_id": "other"}), "edit_request_plan_mismatch"),
        (request.model_copy(update={"source": source_mismatch}), "edit_request_source_mismatch"),
        (
            request.model_copy(update={"prompt_revision": "V99"}),
            "edit_request_prompt_revision_mismatch",
        ),
        (
            request.model_copy(update={"requirements": ()}),
            "edit_request_requirement_mismatch",
        ),
        (
            request.model_copy(update={"preservation": ()}),
            "edit_request_preservation_mismatch",
        ),
        (request.model_copy(update={"edits": ()}), "edit_request_edit_mismatch"),
        (request.model_copy(update={"regions": ()}), "edit_request_region_mismatch"),
        (
            request.model_copy(
                update={
                    "requirements": (
                        request.requirements[0].model_copy(update={"text": "Changed text"}),
                    )
                }
            ),
            "edit_request_requirement_text_mismatch",
        ),
        (
            request.model_copy(
                update={
                    "edits": (
                        request.edits[0].model_copy(update={"change_instruction": "Changed"}),
                    )
                }
            ),
            "edit_request_binding_mismatch",
        ),
        (
            request.model_copy(
                update={
                    "preservation": (
                        request.preservation[0].model_copy(update={"text": "Changed"}),
                    )
                }
            ),
            "edit_request_preservation_text_mismatch",
        ),
    )
    for changed, expected in request_variants:
        assert _request_binding_problem(work, changed) == expected


def test_compiler_editor_and_status_helpers_preserve_exact_identity() -> None:
    work = pipeline_input()
    request = edit_request(work.reviewed_plan)
    result = editor_result()
    assert _editor_result_problem(request, result) is None
    assert (
        _editor_result_problem(request, result.model_copy(update={"request_id": "other"}))
        == "editor_result_request_mismatch"
    )
    assert (
        _editor_result_problem(request, result.model_copy(update={"capability_id": "other"}))
        == "editor_result_capability_mismatch"
    )

    compiled = compile_edit_instruction(request)
    assert _compiled_instruction_problem(request, compiled) is None
    assert _compiled_instruction_problem(request, object()) == "compiled_instruction_type_invalid"
    for changed in (
        replace(compiled, prompt_id="wrong"),
        replace(compiled, revision="wrong"),
        replace(compiled, utf8_bytes=0),
        replace(compiled, sha256="f" * 64),
        replace(compiled, template_sha256="invalid"),
    ):
        assert (
            _compiled_instruction_problem(request, changed)
            == "compiled_instruction_provenance_invalid"
        )
    assert (
        _compiled_instruction_problem(request, replace(compiled, images=()))
        == "compiled_instruction_source_invalid"
    )

    expected = {
        EditorResultStatus.UNSUPPORTED: (PipelineStatus.UNSUPPORTED, "editor_unsupported"),
        EditorResultStatus.FAILED: (PipelineStatus.FAILED, "editor_failed"),
        EditorResultStatus.PROVIDER_BLOCKED: (PipelineStatus.FAILED, "editor_provider_blocked"),
        EditorResultStatus.CANCELLED: (PipelineStatus.CANCELLED, "editor_cancelled"),
        EditorResultStatus.TIMED_OUT: (PipelineStatus.TIMED_OUT, "editor_timed_out"),
    }
    for status, mapped in expected.items():
        assert _map_editor_terminal(editor_result(status)) == mapped
    assert _map_editor_terminal(result) is None

    for final, pipeline_status in (
        (FinalResultStatus.PASSED_AUTOMATED_CHECKS, PipelineStatus.PASSED_AUTOMATED_CHECKS),
        (FinalResultStatus.NEEDS_REVIEW, PipelineStatus.NEEDS_REVIEW),
        (FinalResultStatus.NOT_COMPLETED, PipelineStatus.NOT_COMPLETED),
        (FinalResultStatus.UNSUPPORTED, PipelineStatus.UNSUPPORTED),
        (FinalResultStatus.FAILED, PipelineStatus.FAILED),
    ):
        assert _map_final_status(final) is pipeline_status


def test_replay_hit_requires_exact_key() -> None:
    _, result = no_op_result()
    record = PipelineReplayRecord(key=result.replay_key, result=result)
    assert _replay_hit(None, result.replay_key) is None
    changed = result.replay_key.model_copy(update={"config_sha256": "f" * 64})
    assert _replay_hit(record, changed) is None
    another_job = result.replay_key.model_copy(update={"job_id": "another-job"})
    assert _replay_hit(record, another_job) is None
    assert _replay_hit(record, result.replay_key).replay_disposition is ReplayDisposition.HIT
    assert result.terminal_stage is PipelineStage.PLAN


def test_pipeline_result_rejects_cross_candidate_and_unverified_final_decisions() -> None:
    _, result = no_op_result()
    candidate = editor_result()
    mismatched_technical = technical_report().model_copy(update={"candidate_sha256": "f" * 64})
    with pytest.raises(ValidationError, match="another candidate"):
        CorrectionPipelineResult(
            **{
                **result_values(result),
                "editor_result": candidate,
                "technical_report": mismatched_technical,
            }
        )
    decision = FinalResultDecision(
        status=FinalResultStatus.FAILED,
        reason_codes=("injected_failure",),
        candidate_retained_sha256=None,
        independent_visual_evidence=False,
        trusted_visual_evidence=False,
    )
    with pytest.raises(ValidationError, match="requires technical evidence"):
        CorrectionPipelineResult(**{**result_values(result), "final_decision": decision})


def test_pipeline_maps_preflight_compile_and_editor_exceptions_without_leaking() -> None:
    work = pipeline_input()

    def raise_private(*_: object) -> object:
        raise RuntimeError("private provider detail")

    common = {
        "technical_verifier": raise_private,
        "visual_verifier": raise_private,
        "preservation": NATIVE_ONLY_PRESERVATION,
    }
    preflight = CorrectionPipeline(
        editor=raise_private,  # type: ignore[arg-type]
        capability_preflight=raise_private,  # type: ignore[arg-type]
        **common,  # type: ignore[arg-type]
    ).run(work)
    assert preflight.reason_codes == ("capability_preflight_failed",)
    assert preflight.terminal_stage is PipelineStage.PREFLIGHT

    compile_failure = CorrectionPipeline(
        editor=raise_private,  # type: ignore[arg-type]
        compiler=raise_private,  # type: ignore[arg-type]
        capability_preflight=lambda _: (),
        **common,  # type: ignore[arg-type]
    ).run(work)
    assert compile_failure.reason_codes == ("instruction_compile_failed",)
    assert compile_failure.terminal_stage is PipelineStage.COMPILE

    editor_failure = CorrectionPipeline(
        editor=raise_private,  # type: ignore[arg-type]
        capability_preflight=lambda _: (),
        **common,  # type: ignore[arg-type]
    ).run(work)
    # The class name identifies the failure; the private message never appears.
    assert editor_failure.reason_codes == (
        "editor_execution_failed",
        "editor_error:runtimeerror",
    )
    assert editor_failure.terminal_stage is PipelineStage.EDIT
    assert "private" not in " ".join(editor_failure.reason_codes)

    class CodedError(RuntimeError):
        code = "service_unavailable"

    def raise_coded(*_: object) -> object:
        try:
            raise CodedError("private transport detail")
        except CodedError as cause:
            raise ValueError("private wrapper detail") from cause

    coded_failure = CorrectionPipeline(
        editor=raise_coded,  # type: ignore[arg-type]
        capability_preflight=lambda _: (),
        **common,  # type: ignore[arg-type]
    ).run(work)
    assert coded_failure.reason_codes == (
        "editor_execution_failed",
        "editor_error:valueerror",
        "editor_error:service_unavailable",
    )
    assert "private" not in " ".join(coded_failure.reason_codes)

    invalid_output = CorrectionPipeline(
        editor=lambda *_: object(),  # type: ignore[arg-type,return-value]
        capability_preflight=lambda _: (),
        **common,  # type: ignore[arg-type]
    ).run(work)
    assert invalid_output.reason_codes == ("editor_result_invalid",)
    assert invalid_output.terminal_stage is PipelineStage.EDIT

    wrong_identity = editor_result(EditorResultStatus.FAILED).model_copy(
        update={"request_id": "another-request"}
    )
    mismatched_output = CorrectionPipeline(
        editor=lambda *_: wrong_identity,
        capability_preflight=lambda _: (),
        **common,  # type: ignore[arg-type]
    ).run(work)
    assert mismatched_output.reason_codes == ("editor_result_request_mismatch",)
    assert mismatched_output.terminal_stage is PipelineStage.EDIT
