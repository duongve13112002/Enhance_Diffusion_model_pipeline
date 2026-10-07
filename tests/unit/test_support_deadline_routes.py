"""R3-T CPU contract tests: real pipeline, fake assembly/provider and logical clock.

No transport, model, credential or GPU is used. The composer double reproduces
support assembly's deadline copy into a valid synthetic pipeline input. The real
assembler's completion deadline is covered by ``test_support_deadline_completion.py``.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from prompt_token_fakes import counter_for
from test_correction_pipeline import editor_result, pipeline_input, technical_report, visual_report
from test_gemini_correction_route import _executor
from test_openai_images_correction_route import (
    DUMMY_KEY,
    ROUTE,
    Registry,
    Runtime,
    Visual,
    resolved_for,
)

from image_correction import gemini_correction_route, openai_images_correction_route
from image_correction.candidate_coordinator import CandidateExecutionContext
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineStage,
    PipelineStatus,
    SupportStatus,
)
from image_correction.correction_production import (
    _load_route_capabilities,
    _openai_images_route_config,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import CompiledEditorInstruction
from image_correction.editor_contracts import EditorResult, EditRequest
from image_correction.openai_images_correction_route import OpenAIImagesCorrectionRouteExecutor
from image_correction.support_assembly import SupportAssemblyRequest
from image_correction.technical_verifier import TechnicalVerificationReport
from image_correction.verification_contracts import VerificationReport

CANDIDATE_DEADLINE = 110.0


def _route_fixture(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    route_name: str,
    *,
    now: list[float],
    cancelled: list[bool],
    support_deadline: float,
) -> tuple[Any, CandidateExecutionContext, Any]:
    """Build one route executor, its coordinator context and the patched route module."""

    if route_name == "gemini":
        executor: Any
        executor, context, _, _ = cast(Any, _executor)(monkeypatch)
        module: Any = gemini_correction_route
        monkeypatch.setattr(module, "SecretLoader", lambda _paths: object())
    else:
        # Only resolve a synthetic profile; no listener or outbound request is started.
        resolved = resolved_for(project_tmp, "http://127.0.0.1:12345/v1")
        capabilities = _load_route_capabilities(resolved, ROUTE)
        registry = Registry(capabilities)
        runtime = Runtime(registry)
        config = _openai_images_route_config(resolved, ROUTE)
        executor = OpenAIImagesCorrectionRouteExecutor(
            resolved=resolved,
            service_id=ROUTE,
            capabilities=capabilities,
            config=config,
            registry=cast(Any, registry),
            runtime_loader=lambda: cast(Any, runtime),
            technical_profile=technical_profiles_from_runtime(resolved)[ROUTE],
            sam_client_factory=lambda: cast(
                Any, SimpleNamespace(close=lambda: None, segment=lambda _w: None)
            ),
            credential_provider=lambda: DUMMY_KEY,
            prompt_token_counter=counter_for(config),
        )
        authorization = registry.for_job_route("job-1", ROUTE)
        context = CandidateExecutionContext(
            job_id="job-1",
            ordinal=0,
            service_id=ROUTE,
            capability_id=capabilities.capability_id,
            authorization_id=authorization.authorization_id,
            support_deadline_monotonic=support_deadline,
            deadline_monotonic=CANDIDATE_DEADLINE,
            max_logical_calls=1,
            max_safe_transport_attempts=1,
            retry_ambiguous_outcomes=False,
            gpu_ids=resolved.settings.execution.gpu_ids,
            max_gpu_workers=resolved.settings.execution.max_gpu_workers,
            cancel_requested=lambda: cancelled[0],
        )
        module = openai_images_correction_route
    context = replace(
        context,
        support_deadline_monotonic=support_deadline,
        deadline_monotonic=CANDIDATE_DEADLINE,
        cancel_requested=lambda: cancelled[0],
    )
    # Patch only the route clock, leaving asyncio and hang guards on real time.
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(
        module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    return executor, context, module


@pytest.mark.parametrize("route_name", ["images", "gemini"])
@pytest.mark.parametrize("case", ["after_support", "after_candidate", "equal", "cancel"])
def test_pipeline_owns_candidate_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, route_name: str, case: str
) -> None:
    now = [100.0]
    cancelled = [False]
    support_deadline = 110.0 if case == "equal" else 104.0
    finished_at = 111.0 if case == "after_candidate" else 105.0
    executor, context, module = _route_fixture(
        project_tmp,
        monkeypatch,
        route_name,
        now=now,
        cancelled=cancelled,
        support_deadline=support_deadline,
    )
    seen: list[float] = []
    stages: list[str] = []

    class Composer:
        """Labelled assembly double retaining the production deadline handoff."""

        def __init__(self, **_kwargs: Any) -> None:
            pass

        def compose(
            self, _identity: str, support: SupportAssemblyRequest, **_kwargs: Any
        ) -> SimpleNamespace:
            assert support.deadline_monotonic == context.support_deadline_monotonic
            assert support.sam_timeout_seconds == support_deadline - now[0]

            def editor(
                request: EditRequest, instruction: CompiledEditorInstruction
            ) -> EditorResult:
                stages.append("edit")
                now[0] = finished_at
                cancelled[0] = case == "cancel"
                result = editor_result()
                assert result.provenance is not None
                return result.model_copy(
                    update={
                        "request_id": request.request_id,
                        "provenance": result.provenance.model_copy(
                            update={"request_id": request.request_id}
                        ),
                    }
                )

            def technical(*_args: Any, **_kwargs: Any) -> TechnicalVerificationReport:
                stages.append("technical")
                return cast(TechnicalVerificationReport, cast(Any, technical_report)())

            def visual(*_args: Any, **_kwargs: Any) -> VerificationReport:
                stages.append("visual")
                return visual_report()

            def run(work: CorrectionPipelineInput) -> Any:
                assert work.deadline_monotonic == context.deadline_monotonic
                assert work.deadline_monotonic is not None
                seen.append(work.deadline_monotonic)
                return CorrectionPipeline(
                    editor=editor,
                    technical_verifier=technical,
                    visual_verifier=visual,
                    preservation=NATIVE_ONLY_PRESERVATION,
                    monotonic=lambda: now[0],
                    cancel_requested=context.cancel_requested,
                ).run(work)

            work = pipeline_input(deadline=support.deadline_monotonic).model_copy(
                update={"diagnostic_support_mask_png": b"labelled-synthetic-support-mask"}
            )
            return SimpleNamespace(work=work, runner=run)

    monkeypatch.setattr(module, "ReviewedCorrectionComposer", Composer)
    result = executor.execute(context)
    assert seen == [110.0]  # Candidate work deadline already excludes coordinator cleanup.
    assert executor._calls == {}
    if case == "after_candidate":
        assert result.status is PipelineStatus.TIMED_OUT
        assert result.reason_codes == ("deadline_exceeded",)
        assert result.terminal_stage is PipelineStage.TECHNICAL_VERIFY
        assert stages == ["edit"]
    elif case == "cancel":
        assert result.status is PipelineStatus.CANCELLED
        assert result.reason_codes == ("cancellation_requested",)
        assert stages == ["edit"]
    else:
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
        assert result.terminal_stage is PipelineStage.RESULT_GATE
        assert stages == ["edit", "technical", "visual"]


@pytest.mark.parametrize("route_name", ["images", "gemini"])
@pytest.mark.parametrize(
    "status,reason,expected",
    [
        (
            SupportStatus.NEEDS_REVIEW,
            "support_deadline_expired",
            PipelineStatus.NEEDS_REVIEW,
        ),
        (SupportStatus.UNSUPPORTED, "editor_route_unavailable", PipelineStatus.UNSUPPORTED),
    ],
)
def test_support_refusal_without_an_edit_request_reports_its_own_reason(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    route_name: str,
    status: SupportStatus,
    reason: str,
    expected: PipelineStatus,
) -> None:
    """A refusal run between the two deadlines keeps its support reason, not a timeout.

    Before the pipeline ran on the candidate deadline, the same work finished as
    ``timed_out`` / ``deadline_exceeded`` once the clock passed the support deadline.
    Recorded as an intended outcome shift (R3-T attempt 2, T4).
    """

    now = [100.0]  # The route entry still sees an unexpired support budget.
    executor, context, module = _route_fixture(
        project_tmp,
        monkeypatch,
        route_name,
        now=now,
        cancelled=[False],
        support_deadline=104.0,
    )
    seen: list[float | None] = []

    class Composer:
        """Labelled assembly double: support refused, so no edit request exists."""

        def __init__(self, **_kwargs: Any) -> None:
            pass

        def compose(
            self, _identity: str, support: SupportAssemblyRequest, **_kwargs: Any
        ) -> SimpleNamespace:
            def forbidden(*_args: Any, **_kwargs: Any) -> Any:
                pytest.fail("a support refusal must never reach an editor or verifier")

            # Assembly overran: the refusal is returned between the support (104) and
            # candidate (110) deadlines.
            now[0] = 105.0

            def run(work: CorrectionPipelineInput) -> Any:
                seen.append(work.deadline_monotonic)
                return CorrectionPipeline(
                    editor=forbidden,
                    technical_verifier=forbidden,
                    visual_verifier=forbidden,
                    preservation=NATIVE_ONLY_PRESERVATION,
                    monotonic=lambda: now[0],
                    cancel_requested=context.cancel_requested,
                ).run(work)

            work = pipeline_input(
                support_status=status,
                support_reason_code=reason,
                deadline=support.deadline_monotonic,
            ).model_copy(update={"edit_request": None, "preservation_goals": ()})
            return SimpleNamespace(work=work, runner=run)

    monkeypatch.setattr(module, "ReviewedCorrectionComposer", Composer)
    result = executor.execute(context)
    assert seen == [CANDIDATE_DEADLINE]
    assert result.status is expected
    assert result.terminal_stage is PipelineStage.SUPPORT
    assert result.reason_codes == (reason,)
    assert executor._calls == {}
