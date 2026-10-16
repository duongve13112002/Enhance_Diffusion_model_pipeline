"""B4b route behaviour after a drop (S-F1 pin) and label soundness (decisions 376-378, 384).

Labelled route doubles only: every route returns a canned pipeline result; ``dropped_edit_ids``
is set on the result as the execution-time scope check would set it.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from test_automatic_coordinator import automatic_settings, not_completed
from test_candidate_coordinator import (
    job_store,
    passed_result,
    queue_candidate,
    route,
)

from image_correction.candidate_coordinator import CandidateCoordinator, CandidateExecutionContext
from image_correction.correction_jobs import CorrectionJobState

_COUNTER = itertools.count()


def _result(kind: str, dropped: bool, job_id: str) -> Any:
    result = passed_result(job_id) if kind == "passed" else not_completed(job_id)
    return result.model_copy(update={"dropped_edit_ids": ("ed2",)}) if dropped else result


def _build(
    store: Any, job_id: str, steps: tuple[tuple[str, bool], ...]
) -> tuple[Any, CandidateCoordinator, list[str]]:
    names = tuple(f"route{index}" for index in range(len(steps)))
    calls: list[str] = []
    job = queue_candidate(store, job_id, *names, candidate_review_mode="automatic")

    def behaviour(kind: str, dropped: bool) -> Callable[[CandidateExecutionContext], Any]:
        def execute(context: CandidateExecutionContext) -> Any:
            calls.append(context.service_id)
            return _result(kind, dropped, context.job_id)

        return execute

    routes = tuple(
        route(name, behaviour(kind, dropped), lambda: None)
        for name, (kind, dropped) in zip(names, steps, strict=True)
    )
    coordinator = CandidateCoordinator(
        store=store, routes=routes, settings=automatic_settings(*names)
    )
    return job, coordinator, calls


@pytest.mark.asyncio
async def test_a_later_route_runs_after_a_drop_on_an_earlier_one(project_tmp) -> None:
    """T12/S-F1 (decision 384): the drop is route-independent but the kept edits are not."""

    store = job_store(project_tmp)
    job, coordinator, calls = _build(
        store, "sf1-keep-trying", (("not_completed", True), ("passed", False))
    )

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert calls == ["route0", "route1"]
    assert final.state is CorrectionJobState.COMPLETED


@pytest.mark.asyncio
async def test_every_route_with_a_drop_ends_unverified_after_trying_them_all(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = _build(
        store, "sf1-all-dropped", (("not_completed", True), ("not_completed", True))
    )

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert calls == ["route0", "route1"]
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED


@pytest.mark.asyncio
async def test_a_passing_result_with_a_drop_is_never_accepted_automatically(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = _build(store, "sf1-pass-with-drop", (("passed", True),))

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert calls == ["route0"]
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED


_STEPS = st.tuples(st.sampled_from(["passed", "not_completed"]), st.booleans())


@hypothesis_settings(
    suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=25, deadline=None
)
@given(steps=st.lists(_STEPS, min_size=1, max_size=3))
def test_prop_a_drop_never_carries_a_pass(project_tmp, steps) -> None:
    """COMPLETED only when the delivering route passed and dropped nothing."""

    store = job_store(project_tmp)
    job_id = f"label-prop-{next(_COUNTER)}"
    job, coordinator, calls = _build(store, job_id, tuple(steps))

    final = asyncio.run(coordinator.run_until_pause(job.job_id, expected_etag=job.etag))

    if final.state is CorrectionJobState.COMPLETED:
        kind, dropped = steps[final.candidate_index]
        assert kind == "passed" and not dropped
    else:
        assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert len(calls) == len(set(calls))
