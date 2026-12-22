"""Decision 1048 review F1: a planning dispatch keeps every limit that pass planning enforces.

Under ``single_editor_dispatch`` the real Images Edit executor still runs the pass planning of
``run_reference_passes``: the per-request edit bound (decision 301d) and the user-reference
budget (decision 506) refuse exactly as on the ordinary path, and a plan that would need more
than one pass is refused instead of being split. Each case sends zero requests. The server is
the suite's loopback Images Edit mock with a test-owned dummy key.
"""

from __future__ import annotations

import hashlib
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

import image_correction.config as config_module
import image_correction.openai_images_correction_route as route_module
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_pipeline import PipelineStatus
from image_correction.planning_dispatch import REFUSED_SINGLE_DISPATCH_UNSUPPORTED
from image_correction.user_supplied_references import (
    USER_REFERENCES_OVER_REFERENCE_LIMIT,
    UserSuppliedReference,
)
from tests.support.images_edit_mocks import (
    VLLM_OMNI_FLUX2_KLEIN,
    paint_box_candidate,
    running_mock,
)


def _user_references(count: int) -> tuple[UserSuppliedReference, ...]:
    items = []
    for index in range(count):
        data = f"verified-user-reference-{index}".encode()
        items.append(
            UserSuppliedReference(
                sha256=hashlib.sha256(data).hexdigest(),
                media_type="image/png",
                subject="red coat",
                data=data,
                required=True,
            )
        )
    return tuple(items)


async def _dispatch(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    dispatch: bool = True,
    batching_mode: str | None = None,
    max_edits: int | None = None,
    user_references: int = 0,
    **resolved_options: Any,
) -> tuple[int, list[Any]]:
    """Run one job on the real executor; return the requests sent and the attempt results."""

    if max_edits is not None:
        # Labelled double: the configured per-request bound sits below the plan's edit count.
        monkeypatch.setattr(
            config_module.CorrectionEditBatchingSettings,
            "max_edits_for",
            lambda _self, _service_id: max_edits,
        )
    if user_references:
        real_attach = route_module.attach_user_references

        def attach_more(support: Any, _references: Any, **kwargs: Any) -> Any:
            # Labelled double: the job's verified user references, more than the budget holds.
            return real_attach(support, _user_references(user_references), **kwargs)

        monkeypatch.setattr(route_module, "attach_user_references", attach_more)
    results: list[Any] = []
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, capabilities = build_executor(
            project_tmp, mock, monkeypatch, **resolved_options
        )
        batching = executor._resolved.settings.correction.edit_batching
        assert batching is not None, "the example profile declares edit_batching"
        if batching_mode is not None:
            object.__setattr__(batching, "mode", batching_mode)
        mock.candidate_factory = paint_box_candidate(support_box(capabilities))
        store = job_store(project_tmp)
        job = queue_candidate(store, f"pd-limits-{int(dispatch)}", ROUTE)
        if dispatch:
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
                "application/json",
                json.dumps({"planning_dispatch": {"path": "open_questions"}}).encode(),
            )
        real_execute = executor.execute

        def recording_execute(context: Any) -> Any:
            result = real_execute(context)
            results.append(result)
            return result

        monkeypatch.setattr(executor, "execute", recording_execute)
        coordinator = coordinator_for(store, executor, capabilities)
        coordinator._routes = tuple(
            replace(item, single_dispatch=True) for item in coordinator._routes
        )
        await run_job(coordinator, job)
        sent = len(mock.requests)
    return sent, results


@pytest.mark.asyncio
async def test_the_one_pass_edit_bound_refuses_a_dispatch_unchanged(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent, results = await _dispatch(project_tmp, monkeypatch, batching_mode="one_pass", max_edits=0)
    assert sent == 0
    (result,) = results
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("edit_batch_size_exceeded",)


@pytest.mark.asyncio
async def test_a_plan_that_would_be_split_is_refused_not_split(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass chain (two coupled groups) would send two requests; a dispatch refuses with zero.

    Labelled doubles: pass planning reports two coupled groups and a two-pass partition (the
    fixture plan has one edit), standing in for a plan the route must split.
    """

    import image_correction.reference_pass_execution as passes_module

    planned: list[str] = []

    def two_groups(*_args: Any, **_kwargs: Any) -> tuple[str, str]:
        planned.append("groups")
        return ("group-1", "group-2")

    monkeypatch.setattr(passes_module, "coupling_groups", two_groups)
    monkeypatch.setattr(passes_module, "partition_passes", lambda *_a, **_k: ("p-1", "p-2"))
    monkeypatch.setattr(passes_module, "partition_digest", lambda *_a, **_k: "two-pass")
    # ``sequential`` plans coupled groups for any plan size (``batched`` only above the bound).
    sent, results = await _dispatch(
        project_tmp, monkeypatch, batching_mode="sequential", max_edits=5
    )
    assert planned == ["groups"]
    assert sent == 0
    (result,) = results
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == (REFUSED_SINGLE_DISPATCH_UNSUPPORTED,)


@pytest.mark.asyncio
async def test_the_user_reference_budget_refuses_a_dispatch_unchanged(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent, results = await _dispatch(project_tmp, monkeypatch, user_references=64)
    assert sent == 0
    (result,) = results
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == (USER_REFERENCES_OVER_REFERENCE_LIMIT,)


@pytest.mark.asyncio
async def test_a_route_without_references_refuses_user_references_for_a_dispatch(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent, results = await _dispatch(
        project_tmp, monkeypatch, user_references=1, reference_free=True
    )
    assert sent == 0
    (result,) = results
    assert result.reason_codes == ("references_unsupported",)


@pytest.mark.asyncio
async def test_the_ordinary_job_refuses_the_same_way(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: the dispatch answer above is the ordinary path's own refusal."""

    sent, results = await _dispatch(
        project_tmp, monkeypatch, dispatch=False, batching_mode="one_pass", max_edits=0
    )
    assert sent == 0
    (result,) = results
    assert result.reason_codes == ("edit_batch_size_exceeded",)


@pytest.mark.asyncio
async def test_a_dispatch_within_every_limit_still_sends_one_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent, results = await _dispatch(project_tmp, monkeypatch)
    assert sent == 1
    assert len(results) == 1
