"""R3-FIX-282-B D1: a product ``n`` is split into per-call ``max_n`` chunks and the chunks are
queued through one heavy hold, up to ``generators.<id>.batch.parallel_calls`` in flight
(decisions 278, 281a, 282a).

Fail-closed invariants under test (task file I-CONC-1..4): candidates are ingested in plan
order whatever finishes first; a failed or overrun call fails exactly its own seeds; a job
cancel cancels every started call and frees the heavy slot; a measured call time that
cannot fit the stage deadline refuses the job at admission and nothing else does. The
consecutive, non-repeating seed split is the property
``test_property_chunks_cover_the_range_once_in_order_within_the_per_call_limit`` in
``test_generation_registry.py``. Labelled doubles only; nothing here is live inference.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import GenerationPipelineSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationPipelineError, GenerationSubmission
from image_correction.image_generation import GenerationError
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    finished,
    no_sleep,
    short_deadlines,
    submit,
    until,
)

State = GenerationJobState


def windowed_settings(width: int, **batch: Any) -> GenerationPipelineSettings:
    """The dev profile (per-call ``max_n`` 2) with ``width`` calls in flight."""

    base = pipeline_settings()
    generator = base.generators[GENERATOR]
    assert generator.batch is not None
    changed = generator.batch.model_copy(update={"parallel_calls": width, **batch})
    generators = {**base.generators, GENERATOR: generator.model_copy(update={"batch": changed})}
    return base.model_copy(update={"generators": generators})


@pytest.mark.parametrize(("width", "peak"), [(1, 1), (2, 2)])
@pytest.mark.asyncio
async def test_parallel_calls_bound_the_calls_in_flight(
    tmp_path: Path, width: int, peak: int
) -> None:
    """Measured, not claimed: width 1 stays sequential, width 2 keeps two calls in flight."""

    settings = windowed_settings(width)
    stages = ScriptedStages(settings)
    inside = {"now": 0, "peak": 0}

    async def busy(_context: Any, _call: Any) -> None:
        inside["now"] += 1
        inside["peak"] = max(inside["peak"], inside["now"])
        await asyncio.sleep(0.1)
        inside["now"] -= 1

    stages.on_generate = busy
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=6, seed=10)
    assert job.state is State.COMPLETED
    assert inside["peak"] == peak
    assert [call.seed for call, _, _ in stages.calls["generate_args"]] == [10, 12, 14]
    assert [item["seed"] for item in job.record["generation"]["candidates"]] == list(range(10, 16))
    await service.aclose()


@pytest.mark.asyncio
async def test_candidates_are_ingested_in_plan_order_when_a_later_call_finishes_first(
    tmp_path: Path,
) -> None:
    settings = windowed_settings(2)
    stages = ScriptedStages(settings)
    order: list[int] = []

    async def first_is_slow(_context: Any, call: Any) -> None:
        if call.seed == 10:
            await asyncio.sleep(0.2)
        order.append(call.seed)

    stages.on_generate = first_is_slow
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=4, seed=10)
    assert order == [12, 10]  # the second call really finished first
    assert job.state is State.COMPLETED
    candidates = job.record["generation"]["candidates"]
    assert [item["seed"] for item in candidates] == [10, 11, 12, 13]
    assert [item["index"] for item in candidates] == [0, 1, 2, 3]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_failed_call_in_the_window_fails_only_its_own_seeds(tmp_path: Path) -> None:
    settings = windowed_settings(2)
    stages = ScriptedStages(settings)

    def middle_fails(_context: Any, call: Any) -> None:
        if call.seed == 12:
            raise GenerationError("generation_transport_failed", 502)

    stages.on_generate = middle_fails
    service, _, _ = make_service(tmp_path, stages, settings=settings, sleep=no_sleep)
    job = await finished(service, n=6, seed=10)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "n_incomplete" in job.record["caps"]
    generation = job.record["generation"]
    assert generation["failed_seeds"] == [12, 13]
    assert generation["last_failure"] == "generator_failed"
    assert job.record["generator_errors"] == ["generation_transport_failed"]
    assert [item["seed"] for item in generation["candidates"]] == [10, 11, 14, 15]
    await service.aclose()


@pytest.mark.asyncio
async def test_cancellation_mid_batch_aborts_every_started_call_and_releases_the_gpu_lease(
    tmp_path: Path,
) -> None:
    settings = windowed_settings(2)
    stages = ScriptedStages(settings)
    started: list[int] = []
    cancelled: list[int] = []

    async def hang(_context: Any, call: Any) -> None:
        started.append(call.seed)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(call.seed)
            raise

    stages.on_generate = hang
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await submit(service, n=6, seed=10)
    await until(lambda: len(started) == 2)
    await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    assert final.state is State.CANCELLED
    assert sorted(cancelled) == [10, 12] and started == [10, 12]  # the third never started
    assert stages.released == [job.job_id]
    # The heavy hold is returned: every slot is free and nobody waits.
    assert service._heavy._value == settings.admission.max_concurrent_heavy_stages
    assert service._heavy.waiting() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stage_overrun_fails_every_call_in_flight_and_keeps_finished_ones(
    tmp_path: Path,
) -> None:
    settings = windowed_settings(2).model_copy(update={"deadlines": short_deadlines()})
    stages = ScriptedStages(settings)

    async def later_calls_hang(_context: Any, call: Any) -> None:
        if call.seed != 10:
            await asyncio.sleep(10)

    stages.on_generate = later_calls_hang
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=6, seed=10)
    assert job.state is State.COMPLETED_UNVERIFIED
    generation = job.record["generation"]
    assert generation["last_failure"] == "generation_timeout"
    # Call 10 finished; calls 12 and 14 were both in flight when the stage ran out.
    assert sorted(generation["failed_seeds"]) == [12, 13, 14, 15]
    assert [item["seed"] for item in generation["candidates"]] == [10, 11]
    assert "n_incomplete" in job.record["caps"]
    await service.aclose()


@pytest.mark.asyncio
async def test_generation_split_batches_respect_job_deadline_across_calls(
    tmp_path: Path,
) -> None:
    """A measured call time over the stage deadline refuses at admission, with no job."""

    # 3 calls (n 6, max_n 2), 2 in flight: 2 waves of 1800 s = 3600 s, the dev limit.
    measured = {"status": "measured", "measurement_sha256": "a" * 64}
    fits = windowed_settings(2, **measured, seconds_per_call=1800.0)
    service, stages, store = make_service(tmp_path / "fits", settings=fits)
    job = await finished(service, n=6)
    assert job.state is State.COMPLETED
    await service.aclose()

    over = windowed_settings(2, **measured, seconds_per_call=1800.5)
    service, stages, store = make_service(tmp_path / "over", settings=over)
    with pytest.raises(GenerationPipelineError) as raised:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(stages.plan_text, n=6),
        )
    assert (raised.value.code, raised.value.status) == ("generation_deadline_infeasible", 400)
    assert raised.value.detail is not None and "3600" in raised.value.detail
    assert stages.events == [] and store.count_open() == 0
    # The same profile admits a count that fits.
    job = await finished(service, n=4)
    assert job.state is State.COMPLETED
    await service.aclose()
