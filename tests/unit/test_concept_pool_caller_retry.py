"""POOLFIX (R-206, R-242): the route-A caller asks an unusable catalogue again inside its deadline.

Class 11 of the task: the caller's own deadline while it asks again. The pool client and Claude are
the labelled doubles of ``route_a_doubles``; the stage, its record and its settings are real.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from image_correction.concept_pool_contracts import (
    POOL_FAILURES,
    ConceptPoolRequest,
    ConceptPoolResponse,
)
from image_correction.concept_selection_schema import PICKED, POOL_FAILED, POOL_UNAVAILABLE
from tests.unit.route_a_doubles import PoolDouble, concept, same, stage_for
from tests.unit.test_generation_concept_selection import run


class ScriptedPool(PoolDouble):
    """Labelled double: one step per request (a failure code, ``ok``, ``error:<code>`` or
    ``hang``); the last step repeats."""

    def __init__(self, *steps: str) -> None:
        super().__init__(default=[concept(1)])
        self.steps = steps

    async def pool(self, request: ConceptPoolRequest) -> ConceptPoolResponse:
        step = self.steps[min(len(self.requests), len(self.steps) - 1)]
        if step == "hang":
            self.requests.append(request)
            await asyncio.sleep(30.0)
        self.error = step.removeprefix("error:") if step.startswith("error:") else None
        self.failed = None if step == "ok" or self.error is not None else step
        return await super().pool(request)


def fast(**changes: Any) -> dict[str, Any]:
    return {"pool_timeout_seconds": 5.0, "pool_retry_interval_seconds": 0.01, **changes}


async def test_an_unusable_catalogue_is_asked_again_until_it_answers(project_tmp: Path) -> None:
    pool = ScriptedPool("catalogue_unusable", "catalogue_unusable", "ok")
    stage, _, fake, _ = stage_for(project_tmp, same("C1", of=1), pool=pool, selection=fast())

    selection, record = await run(stage)

    assert record.keywords[0].outcome == PICKED and len(selection.picks) == 1
    assert len(pool.requests) == 3 and len(fake.calls) == 1
    # The same request each time, so the pool binding of the last answer is this job's.
    assert len({request.sha256() for request in pool.requests}) == 1


@pytest.mark.parametrize("last", ["catalogue_unusable", "hang"])
async def test_the_deadline_keeps_the_outcome_of_a_failed_pool(
    project_tmp: Path, last: str
) -> None:
    pool = ScriptedPool("catalogue_unusable", last)
    stage, _, fake, _ = stage_for(
        project_tmp,
        pool=pool,
        selection=fast(pool_timeout_seconds=0.4, pool_retry_interval_seconds=0.05),
    )

    # The hanging answer takes 30 s; the keyword's own deadline ends it long before.
    selection, record = await asyncio.wait_for(run(stage), 5.0)

    row = record.keywords[0]
    assert selection.picks == {} and fake.calls == []
    assert (row.outcome, row.detail) == (POOL_FAILED, "catalogue_unusable")
    assert len(pool.requests) >= 2


async def test_the_interval_is_the_profile_value(project_tmp: Path) -> None:
    pool = ScriptedPool("catalogue_unusable")
    stage, _, _, _ = stage_for(
        project_tmp,
        pool=pool,
        selection=fast(pool_timeout_seconds=0.5, pool_retry_interval_seconds=0.3),
    )

    await run(stage)

    # One wait of 0.3 s fits into 0.5 s, a second one does not.
    assert len(pool.requests) == 2


@pytest.mark.parametrize("code", sorted(set(POOL_FAILURES) - {"catalogue_unusable"}))
async def test_every_other_failure_is_final_at_the_first_answer(
    project_tmp: Path, code: str
) -> None:
    pool = ScriptedPool(code, "ok")
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=fast())

    _, record = await run(stage)

    assert (record.keywords[0].outcome, record.keywords[0].detail) == (POOL_FAILED, code)
    assert len(pool.requests) == 1


async def test_a_service_that_goes_away_while_asking_again_is_named(project_tmp: Path) -> None:
    pool = ScriptedPool("catalogue_unusable", "error:knowledge_transport_failed")
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=fast())

    _, record = await run(stage)

    row = record.keywords[0]
    assert (row.outcome, row.detail) == (POOL_UNAVAILABLE, "knowledge_transport_failed")


async def test_a_cancelled_job_stops_asking(project_tmp: Path) -> None:
    pool = ScriptedPool("catalogue_unusable")
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=fast())
    task = asyncio.create_task(run(stage))
    async with asyncio.timeout(5.0):
        while len(pool.requests) < 2:
            await asyncio.sleep(0.005)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    asked = len(pool.requests)
    await asyncio.sleep(0.05)

    assert len(pool.requests) == asked
