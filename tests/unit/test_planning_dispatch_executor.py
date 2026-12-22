"""Decision 1048 (Q5): the real Images Edit executor sends one editor request per dispatch.

A planning dispatch attempt (``CandidateExecutionContext.single_editor_dispatch``) runs pass
planning only (never a pass chain, review F1) and no same-editor rounds, and a second
editor call in the same attempt is refused before transport. The server is the suite's
loopback Images Edit mock with a test-owned dummy key; no provider or network call is made.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_candidate_coordinator import job_store, queue_candidate
from test_openai_images_correction_route import (
    DUMMY_KEY,
    MODEL,
    ROUTE,
    build_executor,
    coordinator_for,
    run_job,
    support_box,
)

import image_correction.openai_images_correction_route as route_module
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.editor_contracts import EditorResultStatus
from image_correction.planning_dispatch import (
    REFUSED_SECOND_DISPATCH,
    REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
)
from tests.support.images_edit_mocks import (
    VLLM_OMNI_FLUX2_KLEIN,
    paint_box_candidate,
    running_mock,
)


@pytest.mark.asyncio
async def test_a_dispatch_attempt_sends_one_request_and_refuses_a_second(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seconds: list[Any] = []
    captured: list[tuple[Any, Any, Any]] = []
    real_route = route_module.CorrectionEditorRoute
    real_finalize = route_module.finalize_auto_reference_result

    def recording_route(*args: Any, **kwargs: Any) -> Any:
        editor = kwargs["editor"]

        def wrapper(request: Any, instruction: Any) -> Any:
            captured.append((editor, request, instruction))
            return editor(request, instruction)

        return real_route(*args, **{**kwargs, "editor": wrapper})

    def finalize_then_call_again(result: Any, *args: Any, **kwargs: Any) -> Any:
        # Labelled probe: a second editor call in the same attempt, after the first returned.
        editor, request, instruction = captured[0]
        seconds.append(editor(request, instruction))
        return real_finalize(result, *args, **kwargs)

    def no_rounds(**_kwargs: Any) -> Any:
        pytest.fail("a planning dispatch never runs same-editor rounds")

    real_passes = route_module.run_reference_passes
    pass_modes: list[Any] = []

    def planning_only_passes(**kwargs: Any) -> Any:
        # Review F1: pass planning runs (its refusals apply) but may never execute a chain.
        pass_modes.append(kwargs.get("single_pass_refusal"))
        return real_passes(**kwargs)

    monkeypatch.setattr(route_module, "CorrectionEditorRoute", recording_route)
    monkeypatch.setattr(route_module, "finalize_auto_reference_result", finalize_then_call_again)
    monkeypatch.setattr(route_module, "run_edit_rounds", no_rounds)
    monkeypatch.setattr(route_module, "run_reference_passes", planning_only_passes)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, capabilities = build_executor(project_tmp, mock, monkeypatch)
        mock.candidate_factory = paint_box_candidate(support_box(capabilities))
        store = job_store(project_tmp)
        job = queue_candidate(store, "pd-executor", ROUTE)
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            json.dumps({"planning_dispatch": {"path": "open_questions"}}).encode(),
        )
        coordinator = coordinator_for(store, executor, capabilities)
        coordinator._routes = tuple(
            replace(item, single_dispatch=True) for item in coordinator._routes
        )
        outcome = await run_job(coordinator, job)
        sent = len(mock.requests)

    assert sent == 1
    assert len(captured) == 1
    assert pass_modes == [REFUSED_SINGLE_DISPATCH_UNSUPPORTED]
    (second,) = seconds
    assert second.status is EditorResultStatus.UNSUPPORTED
    assert second.reason_codes == (REFUSED_SECOND_DISPATCH,)
    # Not automatic here: the dispatch ends for review, never as a pass.
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
