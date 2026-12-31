"""R3-CONCEPT-BUDGET: the warm pool owns its loads, apart from the request that found them cold.

Invariant under test (fail closed): a missing, late or failed load never reaches a caller as a
usable backend, and no path leaves a task, reservation, lease or model behind after ``aclose``.
The loaders and the host-lease view are labelled test doubles; nothing here loads a model.
Pre-mortem catalogue ids (A1-A15, B1-B3) refer to the Gemini review recorded in
``tasks/archive/closed-20261231/R3_CONCEPT_BUDGET_TASK.md``.
"""

from __future__ import annotations

import asyncio
import gc
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from image_correction.concept_model_pool import (
    _EVENT_LOG_LIMIT,
    MEMBERS,
    ConceptModelPool,
    ConceptModelPoolError,
    ConceptModelPoolSettings,
)
from tests.unit.test_concept_model_pool import (
    DEV,
    FakeBackend,
    FakeSharedLeases,
    _block,
    _cpu_block,
    _paths,
    _warm,
)

# Test-only bounds: far above any passing run (about 1 s), below the limit of a CI job.
SCENARIO_SECONDS = 20.0
CLOSE_SECONDS = 10.0


async def close(pool: ConceptModelPool) -> None:
    """``pool.aclose()`` that fails with ``TimeoutError`` instead of hanging."""

    await asyncio.wait_for(pool.aclose(), CLOSE_SECONDS)


class Loader:
    """A gated loader double: ``entered`` when started, finishes when ``release`` is set."""

    def __init__(
        self,
        log: list[str],
        name: str,
        *,
        fail: bool = False,
        hold_after_cancel: asyncio.Event | None = None,
    ) -> None:
        self.log, self.name, self.fail = log, name, fail
        self.hold_after_cancel = hold_after_cancel
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self) -> FakeBackend:
        self.calls += 1
        self.log.append(f"load:{self.name}")
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.log.append(f"cancelled:{self.name}")
            if self.hold_after_cancel is not None:
                # A loader that does not stop when it is told to (A7), until the test lets it.
                await self.hold_after_cancel.wait()
            raise
        if self.fail:
            self.log.append(f"failed:{self.name}")
            raise RuntimeError("load failed")
        return FakeBackend(self.name, self.log)


def run_checked(scenario: Callable[[], Awaitable[None]]) -> None:
    """Run ``scenario`` and require: no un-retrieved exception, no task left on the loop."""

    errors: list[str] = []

    async def main() -> None:
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: errors.append(str(context.get("message")))
        )
        try:
            # A lifecycle regression must fail here, not hang the run (a bounded wait).
            await asyncio.wait_for(scenario(), SCENARIO_SECONDS)
        finally:
            gc.collect()
            await asyncio.sleep(0.05)
            gc.collect()
        leftover = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        assert leftover == []

    asyncio.run(main())
    assert errors == []


def warm_pool(
    tmp_path: Path,
    log: list[str],
    loaders: dict[str, Any],
    *,
    contended: bool = False,
    idle: float = 900.0,
    **block: Any,
) -> ConceptModelPool:
    settings_ = _warm(idle, 0.05)
    if block:
        data = settings_.model_dump(mode="json")
        data.update(block)
        settings_ = ConceptModelPoolSettings.model_validate(data)
    # Every member has a loader (an unused one is never called), so snapshots list all three.
    complete = {name: loaders.get(name) or Loader(log, name) for name in MEMBERS}
    return ConceptModelPool(
        settings_,
        _paths(tmp_path),
        complete,
        shared_leases=FakeSharedLeases(log, contended=contended),
    )


def leases_balanced(log: list[str]) -> bool:
    return log.count("lease:acquire") == log.count("lease:release")


async def states(pool: ConceptModelPool) -> dict[str, tuple[str, int]]:
    return {
        name: (str(state), leases)
        for name, (state, leases) in (await pool._manager.snapshot()).items()
    }


async def use_once(pool: ConceptModelPool, name: str, results: list[str]) -> None:
    async with pool.use(name) as backend:
        results.append(backend.name)


async def settle_loads(pool: ConceptModelPool) -> None:
    """Wait for every load task the pool owns, then for its done callbacks.

    A load ends by releasing its lease, which crosses a worker-thread hop
    (``AsyncResourceManager.release``), and frees its reservation in a done callback. A
    wall-clock sleep only guesses that this finished: CI run 39000861347 lost that guess on a
    slow Windows runner (reservation still held, example ``cancel_at=[4, 7], release_at=7``).
    The wait is bounded by the scenario deadline; a reservation with no load task behind it is
    still a leak and is seen by the caller's assertions.
    """

    tasks = [load.task for load in pool._loads.values()]
    if tasks:
        await asyncio.wait(tasks)
    await asyncio.sleep(0)
    await asyncio.sleep(0)


def test_a1_ten_simultaneous_callers_share_one_load(tmp_path: Path) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        served: list[str] = []
        callers = [asyncio.create_task(use_once(pool, "reranker", served)) for _ in range(10)]
        await loader.entered.wait()
        await asyncio.sleep(0.05)
        assert loader.calls == 1 and not any(task.done() for task in callers)
        loader.release.set()
        await asyncio.gather(*callers)
        assert served == ["reranker"] * 10
        assert loader.calls == 1 and log.count("lease:acquire") == 1
        assert pool._reserved == {} and pool._loads == {}
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def test_a2_a_caller_that_times_out_leaves_and_the_load_finishes_for_the_next(
    tmp_path: Path,
) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                async with pool.use("reranker"):
                    raise AssertionError("a cold member must not be lent before it loaded")
        # The caller is gone; the pool's load is still running and still holds its reservation.
        assert not loader.release.is_set() and pool._reserved == {"reranker": 1}
        assert (await states(pool))["reranker"][0] == "starting"
        loader.release.set()
        await asyncio.sleep(0.05)
        assert await states(pool) == {
            "restorer": ("stopped", 0),
            "reranker": ("running", 0),
            "embedder": ("stopped", 0),
        }
        served: list[str] = []
        await use_once(pool, "reranker", served)
        assert served == ["reranker"] and loader.calls == 1
        assert pool._reserved == {} and pool._loads == {}
        await close(pool)
        assert leases_balanced(log) and log.count("close:reranker") == 1

    run_checked(scenario)


def test_the_first_waiter_is_served_even_while_a_peer_waits_for_the_gpu(tmp_path: Path) -> None:
    """A11: the load's lease passes to its waiter; the member unloads when the waiter returns."""

    log: list[str] = []
    loader = Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader}, contended=True)
        served: list[str] = []
        caller = asyncio.create_task(use_once(pool, "reranker", served))
        await loader.entered.wait()
        loader.release.set()
        await caller
        assert served == ["reranker"]
        assert (await states(pool))["reranker"] == ("stopped", 0)
        await close(pool)
        assert leases_balanced(log) and log.count("close:reranker") == 1

    run_checked(scenario)


def test_a_prefetch_that_nobody_waits_for_unloads_at_once_when_a_peer_waits(
    tmp_path: Path,
) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader}, contended=True)
        await pool.warm(["reranker"])
        await loader.entered.wait()
        loader.release.set()
        await asyncio.sleep(0.1)
        assert (await states(pool))["reranker"] == ("stopped", 0)
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def run_cancelled_waiters(tmp_path: Path, cancel_at: list[int | None], release_at: int) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        waiters = [
            asyncio.create_task(use_once(pool, "reranker", [])) for _ in range(len(cancel_at))
        ]
        for step in range(9):
            await asyncio.sleep(0)
            if step == release_at:
                loader.release.set()
            for index, when in enumerate(cancel_at):
                if when == step:
                    waiters[index].cancel()
        loader.release.set()
        outcomes = await asyncio.gather(*waiters, return_exceptions=True)
        for outcome in outcomes:
            assert outcome is None or isinstance(outcome, asyncio.CancelledError)
        await settle_loads(pool)
        assert loader.calls <= 1
        assert pool._reserved == {} and pool._loads == {}
        for state, leases in (await states(pool)).values():
            assert leases == 0 and state in {"stopped", "running"}
        await close(pool)
        assert leases_balanced(log)
        assert set((await states(pool)).values()) == {("stopped", 0)}

    run_checked(scenario)


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@example(cancel_at=[4, 7], release_at=7)  # CI run 39000861347 (Windows), replayed as a case
@given(
    cancel_at=st.lists(st.one_of(st.none(), st.integers(0, 7)), min_size=1, max_size=5),
    release_at=st.integers(0, 7),
)
def test_a3_a10_any_interleaving_of_cancelled_waiters_leaks_nothing(
    tmp_path: Path, cancel_at: list[int | None], release_at: int
) -> None:
    run_cancelled_waiters(tmp_path, cancel_at, release_at)


@pytest.mark.parametrize("hop_seconds", [0.0, 0.3])
def test_a3_a10_a_slow_release_hop_ends_with_nothing_reserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hop_seconds: float
) -> None:
    # The load's lease release crosses a worker thread; a stalled runner makes that hop slower
    # than any fixed sleep. The reservation lasts until the load task ends (by design), so the
    # scenario must wait for that task, not for the clock (the 2026-10-17 Windows flake).
    import time

    import image_correction.resources as resources

    original = resources._shared_gpu_admits

    def slow_hop(shared: Any) -> bool:
        time.sleep(hop_seconds)
        return original(shared)

    monkeypatch.setattr(resources, "_shared_gpu_admits", slow_hop)
    run_cancelled_waiters(tmp_path, [4, 7], 7)


def test_a8_a_failed_load_reaches_every_waiter_once_and_starts_no_storm(tmp_path: Path) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker", fail=True)

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        callers = [asyncio.create_task(use_once(pool, "reranker", [])) for _ in range(6)]
        await loader.entered.wait()
        loader.release.set()
        outcomes = await asyncio.gather(*callers, return_exceptions=True)
        assert all(
            isinstance(item, ConceptModelPoolError) and "failed to load" in str(item)
            for item in outcomes
        )
        assert isinstance(outcomes[0].__cause__, RuntimeError)  # type: ignore[union-attr]
        assert loader.calls == 1
        assert (await states(pool))["reranker"] == ("stopped", 0)
        assert pool._reserved == {} and pool._loads == {}
        assert [(item.kind, item.member, item.reason) for item in pool.events] == [
            ("load_failed", "reranker", "RuntimeError")
        ]
        # The next request starts exactly one new load.
        loader.fail = False
        again = asyncio.create_task(use_once(pool, "reranker", []))
        await asyncio.sleep(0.05)
        assert loader.calls == 2
        await again
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def test_a14_a_failed_load_nobody_waits_for_is_recorded_not_logged(tmp_path: Path) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker", fail=True)

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        await pool.warm(["reranker"])
        await loader.entered.wait()
        loader.release.set()
        await asyncio.sleep(0.1)
        assert [item.kind for item in pool.events] == ["load_failed"]
        assert (await states(pool))["reranker"] == ("stopped", 0)
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def test_a5_closing_the_pool_during_a_load_cancels_it_and_releases_everything(
    tmp_path: Path,
) -> None:
    log: list[str] = []
    loader = Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        caller = asyncio.create_task(use_once(pool, "reranker", []))
        await loader.entered.wait()
        await close(pool)
        with pytest.raises(ConceptModelPoolError, match="cancelled"):
            await caller
        assert "cancelled:reranker" in log and leases_balanced(log)
        assert pool._reserved == {} and pool._loads == {}
        assert set((await states(pool)).values()) == {("stopped", 0)}
        # A12: nothing new starts on a closed pool.
        with pytest.raises(ConceptModelPoolError, match="closed"):
            async with pool.use("reranker"):
                pass
        with pytest.raises(ConceptModelPoolError, match="closed"):
            await pool.warm(["reranker"])
        assert loader.calls == 1

    run_checked(scenario)


def test_a6_closing_the_pool_while_a_member_waits_for_room_ends_cleanly(tmp_path: Path) -> None:
    log: list[str] = []
    restorer, embedder = Loader(log, "restorer"), Loader(log, "embedder")

    async def scenario() -> None:
        # Room for one of the pair only: the embedder waits for the restorer's load to settle.
        pool = warm_pool(
            tmp_path,
            log,
            {"restorer": restorer, "embedder": embedder},
            idle=900.0,
        )
        pool._settings = _warm(900.0, 0.05, ram_budget_bytes=10 * (1 << 30), cpu_threads_budget=5)
        first = asyncio.create_task(use_once(pool, "restorer", []))
        await restorer.entered.wait()
        second = asyncio.create_task(use_once(pool, "embedder", []))
        await asyncio.sleep(0.05)
        assert not second.done()
        await close(pool)
        outcomes = await asyncio.gather(first, second, return_exceptions=True)
        assert all(isinstance(item, ConceptModelPoolError) for item in outcomes)
        assert embedder.calls == 0 and leases_balanced(log)
        assert pool._reserved == {} and pool._loads == {}

    run_checked(scenario)


def test_a7_a_loader_that_ignores_cancellation_is_reported_and_keeps_its_lease(
    tmp_path: Path,
) -> None:
    log: list[str] = []

    async def scenario() -> None:
        go = asyncio.Event()
        loader = Loader(log, "reranker", hold_after_cancel=go)
        pool = warm_pool(tmp_path, log, {"reranker": loader}, teardown_seconds=0.1)
        caller = asyncio.create_task(use_once(pool, "reranker", []))
        try:
            await loader.entered.wait()
            with pytest.raises(
                ConceptModelPoolError, match=r"'reranker'.*did not end within teardown_seconds"
            ):
                await close(pool)
            assert not leases_balanced(log)  # the lease stays with the member that did not stop
        finally:
            go.set()
        with pytest.raises(ConceptModelPoolError):
            await caller
        await settle_loads(pool)
        assert pool._loads == {} and pool._reserved == {}
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


@pytest.mark.parametrize("held", [False, True], ids=["idle-resident", "leased-resident"])
def test_a_stuck_load_does_not_keep_another_resident_member_loaded(
    tmp_path: Path, held: bool
) -> None:
    """A7 / review P3-2: the stuck member keeps its lease, every other member is stopped, the
    error names the stuck one, the pool stays closed and a second ``aclose`` finishes cleanly."""

    log: list[str] = []

    async def scenario() -> None:
        go = asyncio.Event()
        restorer = Loader(log, "restorer", hold_after_cancel=go)
        reranker = Loader(log, "reranker")
        reranker.release.set()
        pool = warm_pool(
            tmp_path, log, {"restorer": restorer, "reranker": reranker}, teardown_seconds=0.1
        )
        inside, finish = asyncio.Event(), asyncio.Event()
        outcome: list[BaseException] = []

        async def holder() -> None:
            try:
                async with pool.use("reranker"):
                    inside.set()
                    await finish.wait()
            except BaseException as error:
                outcome.append(error)
                raise

        task = asyncio.create_task(holder())
        try:
            await inside.wait()
            if not held:
                finish.set()
                await task
                outcome.clear()
            assert (await states(pool))["reranker"] == ("running", 1 if held else 0)
            await pool.warm(["restorer"])
            await restorer.entered.wait()
            with pytest.raises(ConceptModelPoolError, match=r"'restorer'") as raised:
                await close(pool)
            assert "'reranker'" not in str(raised.value)
            assert await states(pool) == {
                "restorer": ("starting", 0),
                "reranker": ("stopped", 0),
                "embedder": ("stopped", 0),
            }
            assert log.count("close:reranker") == 1 and pool._closed
            # Only the stuck member's host lease is still held.
            assert log.count("lease:acquire") - log.count("lease:release") == 1
            with pytest.raises(ConceptModelPoolError, match="closed"):
                await pool.warm(["restorer"])
        finally:
            go.set()
            finish.set()
        await asyncio.gather(task, return_exceptions=True)
        if held:
            # The lease holder fails closed: its member was stopped under it (no use-after-stop).
            assert len(outcome) == 1
            assert isinstance(outcome[0], ConceptModelPoolError)
            assert "closed while it was in use" in str(outcome[0])
        await settle_loads(pool)
        assert pool._loads == {} and pool._reserved == {}
        await close(pool)
        await close(pool)  # idempotent
        assert leases_balanced(log) and log.count("close:reranker") == 1
        assert set((await states(pool)).values()) == {("stopped", 0)}

    run_checked(scenario)


def test_a_request_under_a_lease_that_aclose_stops_fails_closed(tmp_path: Path) -> None:
    """A holder that finishes after ``aclose`` stopped its member never gets a result."""

    log: list[str] = []

    async def scenario() -> None:
        reranker = Loader(log, "reranker")
        reranker.release.set()
        pool = warm_pool(tmp_path, log, {"reranker": reranker})
        inside, finish = asyncio.Event(), asyncio.Event()
        results: list[str] = []

        async def holder() -> None:
            async with pool.use("reranker") as backend:
                inside.set()
                await finish.wait()
                results.append(backend.name)  # would be a pass on a stopped backend

        task = asyncio.create_task(holder())
        await inside.wait()
        await close(pool)
        assert log.count("close:reranker") == 1
        finish.set()
        with pytest.raises(ConceptModelPoolError, match="closed while it was in use"):
            await task
        assert leases_balanced(log) and set((await states(pool)).values()) == {("stopped", 0)}

    run_checked(scenario)


def test_a_failure_storm_keeps_only_the_newest_events(tmp_path: Path) -> None:
    """Review P3-3: ``events`` is bounded (safety-bound memory limit), oldest dropped first."""

    log: list[str] = []
    limit = _EVENT_LOG_LIMIT
    attempts = limit + 5

    class Failing(Loader):
        async def __call__(self) -> FakeBackend:
            self.calls += 1
            raise type(f"Failure{self.calls}", (RuntimeError,), {})()

    loader = Failing(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader})
        for _ in range(attempts):
            with pytest.raises(ConceptModelPoolError, match="failed to load"):
                async with pool.use("reranker"):
                    raise AssertionError("a failed load must not lend a backend")
        assert loader.calls == attempts
        events = pool.events
        assert len(events) == limit
        assert [item.reason for item in events] == [
            f"Failure{number}" for number in range(attempts - limit + 1, attempts + 1)
        ]
        await close(pool)

    run_checked(scenario)


@pytest.mark.parametrize("offset", [0.0, 0.01, 0.02, 0.025, 0.03, 0.035, 0.04, 0.2])
def test_a9_a_request_around_the_idle_expiry_is_served_and_leaks_nothing(
    tmp_path: Path, offset: float
) -> None:
    """A9: a request just before, at or after the idle grace gets a backend (the resident one or
    one fresh single-flight load) and the idle stop never unloads a member under its lease."""

    log: list[str] = []
    loader = Loader(log, "reranker")
    loader.release.set()

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"reranker": loader}, idle=0.03)
        served: list[str] = []
        await use_once(pool, "reranker", served)  # resident now, idle clock running
        await asyncio.sleep(offset)
        await use_once(pool, "reranker", served)
        assert served == ["reranker", "reranker"]
        assert loader.calls in (1, 2)
        if offset == 0.0:
            assert loader.calls == 1
        if offset >= 0.2:
            assert loader.calls == 2
        await asyncio.sleep(0.2)
        assert await states(pool) == {
            "restorer": ("stopped", 0),
            "reranker": ("stopped", 0),
            "embedder": ("stopped", 0),
        }
        assert pool._loads == {} and pool._reserved == {}
        assert log.count("close:reranker") == loader.calls
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def test_b3_one_failed_prefetch_does_not_stop_the_other_member(tmp_path: Path) -> None:
    log: list[str] = []
    restorer, reranker = Loader(log, "restorer", fail=True), Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"restorer": restorer, "reranker": reranker})
        await pool.warm(["restorer", "reranker"])
        await asyncio.gather(restorer.entered.wait(), reranker.entered.wait())
        reranker.release.set()
        restorer.release.set()
        await asyncio.sleep(0.1)
        assert await states(pool) == {
            "restorer": ("stopped", 0),
            "reranker": ("running", 0),
            "embedder": ("stopped", 0),
        }
        assert [(item.kind, item.member) for item in pool.events] == [("load_failed", "restorer")]
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def test_a_prefetch_starts_every_cold_member_together_without_waiting(tmp_path: Path) -> None:
    log: list[str] = []
    restorer, reranker = Loader(log, "restorer"), Loader(log, "reranker")

    async def scenario() -> None:
        pool = warm_pool(tmp_path, log, {"restorer": restorer, "reranker": reranker})
        await asyncio.wait_for(pool.warm(["restorer", "reranker"]), 1.0)
        await asyncio.gather(restorer.entered.wait(), reranker.entered.wait())
        restorer.release.set()
        reranker.release.set()
        await asyncio.sleep(0.1)
        assert await states(pool) == {
            "restorer": ("running", 0),
            "reranker": ("running", 0),
            "embedder": ("stopped", 0),
        }
        await pool.warm(["restorer", "reranker"])  # resident: starts nothing
        assert (restorer.calls, reranker.calls) == (1, 1)
        await close(pool)
        assert leases_balanced(log)

    run_checked(scenario)


def test_an_unknown_or_loaderless_member_is_refused_by_prefetch(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        pool = ConceptModelPool(
            _warm(900.0, 0.05),
            _paths(tmp_path),
            {"reranker": Loader(log, "reranker")},
            shared_leases=FakeSharedLeases(log),
        )
        with pytest.raises(ConceptModelPoolError, match="restorer"):
            await pool.warm(["restorer"])
        await close(pool)

    run_checked(scenario)


def test_an_on_demand_pool_keeps_the_load_with_its_caller_and_prefetches_nothing() -> None:
    """Q2 / decision 383: on 8 GB a departed caller's load is cancelled, and the pool winds it
    down (KNOWPRIME: the caller does not wait for a load that cannot stop at once)."""

    log: list[str] = []
    loader = Loader(log, "reranker")
    settings_ = ConceptModelPoolSettings.model_validate(_cpu_block())

    async def scenario() -> None:
        pool = ConceptModelPool(settings_, None, {"reranker": loader})
        await pool.warm(["reranker"])
        assert loader.calls == 0 and pool._loads == {}
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                async with pool.use("reranker"):
                    raise AssertionError("not loaded yet")
        await asyncio.wait(set(pool._on_demand))
        assert "cancelled:reranker" in log and pool._loads == {} and pool._reserved == {}
        assert set((await states(pool)).values()) == {("stopped", 0)}
        await close(pool)

    run_checked(scenario)


def test_the_committed_8gb_profile_is_not_a_warm_pool() -> None:
    assert not ConceptModelPoolSettings.model_validate(_block(DEV)).warm
