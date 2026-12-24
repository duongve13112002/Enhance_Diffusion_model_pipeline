"""POOLFIX (R-206, R-242, R-261): a pool request keeps its catalogue when a build is slow or fails.

Live job G09 lost every reference because the first catalogue build failed once and nothing
repeated it. Invariant: a request ends without a pool only when the index is gone or empty, its own
deadline has passed, the service is closed, or the bounded build attempts are spent. Each attack
class of the task has its test here. The embedder, the restorer and the retry clock are the labelled
doubles of ``test_concept_pool_service``; the lifecycle, the catalogue and the contracts are real.
"""

from __future__ import annotations

import asyncio
import gc
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_pool_contracts import POOL_FAILURES
from image_correction.concept_pool_service import BUILD_FAILURES
from tests.unit.test_concept_catalog import NOW, rights_payload, simple_records, wrap
from tests.unit.test_concept_pool_service import Harness

UNIQUE_TEXTS = 4  # Two concepts, each with a label and a described vector text.


@asynccontextmanager
async def closing(project_tmp: Path, **changes: Any) -> AsyncIterator[Harness]:
    """A harness that is not started, one text per embedding batch."""

    item = Harness(project_tmp, **changes)
    item.embedder.batch_size = 1
    try:
        yield item
    finally:
        await asyncio.wait_for(item.service.close(), 10.0)


def failing_on(*calls: int) -> Callable[[int], Awaitable[None]]:
    async def hook(call: int) -> None:
        if call in calls:
            raise RuntimeError("a private embedder message")

    return hook


async def always_failing(_call: int) -> None:
    raise RuntimeError("a private embedder message")


async def until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5.0):
        while not condition():
            await asyncio.sleep(0.005)


# Class 1: the build fails on batch N.


@pytest.mark.parametrize("batch", [1, 2, UNIQUE_TEXTS])
async def test_a_failed_batch_is_retried_without_a_request_and_no_batch_is_embedded_twice(
    project_tmp: Path, batch: int
) -> None:
    async with closing(project_tmp) as env:
        env.embedder.on_documents = failing_on(batch)
        await env.ready()
        calls = list(env.embedder.document_calls)
        code = env.service.last_build_failure
        answer = await env.pool("phở bò")
    assert answer.status == "ok"
    # Every text once, and only the failed batch a second time.
    assert len(calls) == UNIQUE_TEXTS + 1 and len(set(calls)) == UNIQUE_TEXTS
    assert calls[batch - 1] == calls[batch]
    assert env.sleeps == [30.0] and code == "embedder_batch_failed"


async def test_a_request_that_waits_through_a_failed_attempt_gets_the_retried_catalogue(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp) as env:
        env.hold_sleep = asyncio.Event()
        env.embedder.on_documents = failing_on(2)
        await env.service.start()
        waiting = asyncio.create_task(env.pool("phở bò"))
        await until(lambda: len(env.sleeps) == 1)
        assert not waiting.done()
        env.hold_sleep.set()
        answer = await waiting
    assert answer.status == "ok"


async def test_retry_count_and_delay_are_the_profile_values(project_tmp: Path) -> None:
    async with closing(
        project_tmp, catalogue_build_retries=4, catalogue_build_retry_delay_seconds=7.5
    ) as env:
        env.embedder.on_documents = always_failing
        await env.ready()
        assert len(env.embedder.document_calls) == 5 and env.sleeps == [7.5] * 4
    async with closing(project_tmp, catalogue_build_retries=0) as env:
        env.embedder.on_documents = always_failing
        await env.ready()
        assert len(env.embedder.document_calls) == 1 and env.sleeps == []


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ("load", "catalogue_load_failed"),
        ("identity", "embedder_identity_failed"),
        ("batch", "embedder_batch_failed"),
        ("count", "embedder_batch_failed"),
    ],
)
async def test_each_failed_step_has_its_fixed_code_and_leaks_no_message(
    project_tmp: Path, caplog: pytest.LogCaptureFixture, setup: str, code: str
) -> None:
    async def broken(*_args: Any) -> Any:
        raise RuntimeError("a private embedder message")

    async def short(_texts: Any) -> list[tuple[float, ...]]:
        return []

    async with closing(project_tmp, catalogue_build_retries=0) as env:
        if setup == "load":
            env._load = broken  # type: ignore[method-assign]
        elif setup == "identity":
            env.embedder.identity = broken  # type: ignore[method-assign]
        else:
            env.embedder.embed_documents = (  # type: ignore[method-assign]
                broken if setup == "batch" else short
            )
        with caplog.at_level(logging.WARNING, logger="image_correction.concept_pool_stack"):
            await env.ready()
        answer = await env.pool("phở bò")
        assert env.service.last_build_failure == code
    assert answer.failure == BUILD_FAILURES[code]
    assert f"stage=catalogue failure={code} exception=" in caplog.text
    assert "private" not in caplog.text


def test_every_build_failure_maps_into_the_closed_pool_vocabulary() -> None:
    assert set(BUILD_FAILURES.values()) <= set(POOL_FAILURES)


@given(failures=st.lists(st.booleans(), min_size=1, max_size=12), retries=st.integers(0, 3))
def test_property_attempts_are_bounded_and_no_finished_batch_is_repeated(
    tmp_path_factory: pytest.TempPathFactory, failures: list[bool], retries: int
) -> None:
    async def scenario() -> None:
        env = Harness(tmp_path_factory.getbasetemp(), catalogue_build_retries=retries)
        env.embedder.batch_size = 1
        done: list[tuple[str, ...]] = []

        async def scripted(call: int) -> None:
            if call <= len(failures) and failures[call - 1]:
                raise RuntimeError("scripted")
            done.append(env.embedder.document_calls[-1])

        env.embedder.on_documents = scripted
        try:
            await env.ready()
            answer = await env.pool("phở bò")
        finally:
            await env.service.close()
        assert len(done) == len(set(done)) <= UNIQUE_TEXTS
        assert len(env.sleeps) <= retries
        assert (answer.status == "ok") == (len(done) == UNIQUE_TEXTS)

    asyncio.run(scenario())


# Class 2: the build times out.


async def test_a_timed_out_attempt_is_retried_and_keeps_its_batches(project_tmp: Path) -> None:
    async with closing(project_tmp, catalogue_build_seconds=0.2) as env:

        async def hang_once(call: int) -> None:
            if call == 3:
                await asyncio.sleep(30.0)

        env.embedder.on_documents = hang_once
        await env.ready()
        answer = await env.pool("phở bò")
        code = env.service.last_build_failure
    assert answer.status == "ok" and code == "catalogue_build_timeout"
    assert len(env.embedder.document_calls) == UNIQUE_TEXTS + 1


async def test_a_wait_that_outlasts_the_request_deadline_is_unusable_and_the_build_goes_on(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, pool_seconds=0.2) as env:
        gate = asyncio.Event()

        async def blocked(_call: int) -> None:
            await gate.wait()

        env.embedder.on_documents = blocked
        await env.service.start()
        late = await env.pool("phở bò")
        counters = (env.service._waiting, env.service._running)
        gate.set()
        after = await env.pool("phở bò")
    assert late.failure == "catalogue_unusable" and counters == (0, 0)
    assert after.status == "ok" and env.records_calls == 1


# Class 3: the build is cancelled at shutdown.


@pytest.mark.parametrize("swallowed", [False, True])
async def test_close_ends_a_build_that_is_embedding(project_tmp: Path, swallowed: bool) -> None:
    async with closing(project_tmp) as env:
        entered = asyncio.Event()

        async def hang(_call: int) -> None:
            entered.set()
            try:
                await asyncio.sleep(30.0)
            except asyncio.CancelledError:
                if swallowed:
                    raise RuntimeError("a client that hides the cancellation") from None
                raise

        env.embedder.on_documents = hang
        await env.service.start()
        await entered.wait()
        build = env.service._build
        await asyncio.wait_for(env.service.close(), 2.0)
        assert build is not None and build.done()
    assert len(env.embedder.document_calls) == 1 and env.sleeps == []


async def test_close_ends_a_build_that_is_waiting_for_its_next_attempt(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:
        env.hold_sleep = asyncio.Event()
        env.embedder.on_documents = always_failing
        await env.service.start()
        await until(lambda: len(env.sleeps) == 1)
        build = env.service._build
        await asyncio.wait_for(env.service.close(), 2.0)
        assert build is not None and build.cancelled()
    assert len(env.embedder.document_calls) == 1


async def test_a_closed_service_starts_no_build(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:
        await env.service.close()
        await env.service.start()
        assert env.service._build is None


# Class 4: the key changes during a build.


async def test_a_key_change_during_a_build_is_followed_at_once_without_spending_an_attempt(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, catalogue_build_retries=0) as env:

        async def commit(call: int) -> None:
            if call == 2:
                env.generation += 1
                env.records = [*env.records, *simple_records("new-one", "New one", asset_id="a-n")]

        env.embedder.on_documents = commit
        await env.service.start()
        answer = await env.pool("phở bò")
        active = env.service._active
        assert active is not None and active.key == ("rev-1", 1)
        assert "new-one" in active.vectors
    assert answer.status == "ok" and env.sleeps == []
    # The new key embeds only the text the first catalogue did not have.
    assert len(env.embedder.document_calls) == len(set(env.embedder.document_calls))


async def test_a_load_refused_because_the_store_moved_is_not_a_failure_of_the_new_key(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, catalogue_build_retries=0) as env:
        load = env._load

        async def moved() -> list[Any]:
            if env.generation == 0:
                env.generation = 1
                raise RuntimeError("the catalogue inputs changed during build")
            return await load()

        env._load = moved  # type: ignore[method-assign]
        await env.service.start()
        answer = await env.pool("phở bò")
    assert answer.status == "ok" and env.sleeps == []


async def test_a_retry_uses_the_key_that_is_current_after_the_delay(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:
        env.hold_sleep = asyncio.Event()
        env.embedder.on_documents = failing_on(1)
        await env.service.start()
        await until(lambda: len(env.sleeps) == 1)
        env.revision = "rev-2"
        env.hold_sleep.set()
        await env.settle()
        active = env.service._active
        assert active is not None and active.key == ("rev-2", 0)


async def test_a_build_ends_quietly_when_the_index_goes_away(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:

        async def deactivate(_call: int) -> None:
            env.revision = None
            raise RuntimeError("down")

        env.embedder.on_documents = deactivate
        await env.ready()
        gone = await env.pool("phở bò")
        env.embedder.on_documents = None
        env.revision = "rev-1"
        back = await env.pool("phở bò")
    assert gone.failure == "catalogue_unusable" and back.status == "ok"


async def test_an_unreadable_key_between_attempts_does_not_end_the_retries(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp) as env:
        key, reads = env._key, 0

        async def flaky() -> Any:
            nonlocal reads
            reads += 1
            if reads in (2, 3):
                raise RuntimeError("the store is busy")
            return await key()

        env.service._catalogue_key = flaky
        env.embedder.on_documents = failing_on(1)
        await env.ready()
        assert env.service._active is not None


# Class 5: rights lapse.


def _expiring(env: Harness, **grants: Any) -> None:
    kept = [record for record in env.records if record.record_id != "rights-1"]
    env.records = [
        *kept,
        *(wrap(rights_payload(expires_at=at), name) for name, at in grants.items()),
    ]


async def test_a_lapsed_catalogue_is_rebuilt_for_the_waiting_request_when_rights_are_renewed(
    project_tmp: Path,
) -> None:
    expiry = NOW + timedelta(hours=1)
    async with closing(project_tmp) as env:
        _expiring(env, first=expiry)
        await env.ready()
        env.clock = expiry
        _expiring(env, second=expiry + timedelta(hours=1))
        renewed = await env.pool("phở bò")
    assert renewed.status == "ok"
    # Nothing is embedded again for unchanged texts.
    assert len(env.embedder.document_calls) == UNIQUE_TEXTS


async def test_rights_that_lapse_during_a_build_never_publish_that_catalogue(
    project_tmp: Path,
) -> None:
    expiry = NOW + timedelta(hours=1)
    async with closing(project_tmp, catalogue_build_retries=0) as env:
        _expiring(env, only=expiry)

        async def lapse(call: int) -> None:
            if call == UNIQUE_TEXTS:
                env.clock = expiry

        env.embedder.on_documents = lapse
        await env.ready()
        assert env.service._active is None
        assert env.service.last_build_failure == "catalogue_rights_lapsed"
        answer = await env.pool("phở bò")
    assert answer.failure == "catalogue_unusable"


# Classes 6 and 7: two builds racing, a waiter whose caller cancelled.


async def test_waiting_requests_share_one_build_inside_the_admission_limits(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, max_concurrent_requests=2, max_queue_requests=1) as env:
        gate = asyncio.Event()

        async def blocked(_call: int) -> None:
            await gate.wait()

        env.embedder.on_documents = blocked
        # No start(): the requests themselves race to begin the build.
        waiting = [asyncio.create_task(env.pool("phở bò", job=f"job-{i}")) for i in range(3)]
        await until(lambda: env.service._running == 2 and env.service._waiting == 1)
        refused = await env.pool("phở bò", job="job-x")
        gate.set()
        answers = await asyncio.gather(*waiting)
    assert refused.failure == "retrieval_busy"
    assert [answer.status for answer in answers] == ["ok"] * 3
    assert env.records_calls == 1 and len(env.embedder.document_calls) == UNIQUE_TEXTS


async def test_a_cancelled_waiter_frees_its_slot_and_stops_neither_the_build_nor_the_others(
    project_tmp: Path,
) -> None:
    errors: list[str] = []
    asyncio.get_running_loop().set_exception_handler(
        lambda _loop, context: errors.append(context["message"])
    )
    async with closing(project_tmp) as env:
        gate = asyncio.Event()

        async def blocked(_call: int) -> None:
            await gate.wait()

        env.embedder.on_documents = blocked
        await env.service.start()
        gone, stays = (asyncio.create_task(env.pool("phở bò", job=job)) for job in ("a", "b"))
        await until(lambda: env.service._running == 2)
        gone.cancel()
        with pytest.raises(asyncio.CancelledError):
            await gone
        running = env.service._running
        gate.set()
        answer = await stays
        gc.collect()
    assert running == 1 and answer.status == "ok" and env.records_calls == 1
    assert errors == []


# Class 8: retry storm in the failed state.


async def test_the_failed_state_answers_at_once_and_allows_one_probe_per_delay(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, catalogue_build_retries=1) as env:
        env.embedder.on_documents = always_failing
        await env.ready()
        assert len(env.embedder.document_calls) == 2
        held = [await env.pool("phở bò") for _ in range(20)]
        assert {answer.failure for answer in held} == {"embedder_failed"}
        assert len(env.embedder.document_calls) == 2
        # Past the delay the requests share one attempt, not a new series, and are held again.
        env.skipped += 30.0
        probed = await asyncio.gather(*(env.pool("phở bò") for _ in range(2)))
        again = await env.pool("phở bò")
        assert {answer.failure for answer in (*probed, again)} == {"embedder_failed"}
        assert len(env.embedder.document_calls) == 3 and env.sleeps == [30.0]
        # A repaired embedder is found by the next probe, without a restart.
        env.embedder.on_documents = None
        env.skipped += 30.0
        repaired = await env.pool("phở bò")
    assert repaired.status == "ok"


async def test_a_new_key_leaves_the_failed_state_with_a_full_series(project_tmp: Path) -> None:
    async with closing(project_tmp, catalogue_build_retries=1) as env:
        env.embedder.on_documents = failing_on(1, 2, 3)
        await env.ready()
        env.revision = "rev-2"
        answer = await env.pool("phở bò")
    assert answer.status == "ok" and env.sleeps == [30.0, 30.0]


async def test_an_empty_catalogue_is_unusable_and_is_not_a_build_failure(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp) as env:
        env.membership = set()  # No indexed asset, so no concept can be offered.
        await env.ready()
        answers = [await env.pool("phở bò") for _ in range(3)]
        assert env.service.last_build_failure is None
    assert {answer.failure for answer in answers} == {"catalogue_unusable"}
    assert env.records_calls == 1


# Class 9: close during a wait.


async def test_close_answers_a_waiting_request_at_once(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:

        async def hang(_call: int) -> None:
            await asyncio.sleep(30.0)

        env.embedder.on_documents = hang
        await env.service.start()
        waiting = asyncio.create_task(env.pool("phở bò"))
        await until(lambda: len(env.embedder.document_calls) == 1 and env.service._running == 1)
        await env.service.close()
        answer = await asyncio.wait_for(waiting, 2.0)
        assert env.service._build is not None and env.service._build.done()
    assert answer.failure == "internal_error" and len(env.embedder.document_calls) == 1


# Class 10: the embedder identity changes between two attempts.


async def test_kept_batches_of_another_embedder_identity_are_embedded_again(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp) as env:

        async def replaced(call: int) -> None:
            if call == 3:
                env.embedder.digest = "f" * 64
                raise RuntimeError("an embedding batch carries another identity")

        env.embedder.on_documents = replaced
        await env.ready()
        active = env.service._active
        assert active is not None and active.identity.sha256() == "f" * 64
    # Two finished batches, the failed one, then every text under the new identity.
    assert len(env.embedder.document_calls) == 3 + UNIQUE_TEXTS
    assert len(set(env.embedder.document_calls[3:])) == UNIQUE_TEXTS
