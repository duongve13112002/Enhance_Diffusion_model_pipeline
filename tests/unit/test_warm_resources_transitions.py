"""R3-POLICY-CHOICES review N1/N2: warm-pool transitions run outside the manager lock.

Requirements: R-257 (warm pool), R-061 (resource lifecycle); decision 320(2), CLAUDE.md 8.
Bug classes: a start or stop under the manager-wide lock that blocks every other resource;
start arguments shared between concurrent callers (last writer wins); a waiter not bounded
by its own deadline or cancel; a failed stop that is terminal forever or that drops the host
lease while the process may still hold VRAM. All callbacks and leases are labelled doubles.
"""

from __future__ import annotations

import asyncio
import random
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from typing import Any

import pytest

from image_correction.resources import (
    AsyncResourceManager,
    ResourceFootprint,
    ResourceLifecycleError,
    ResourceManager,
    ResourceState,
    ResourceWaitError,
    SharedGpu,
    WarmBudgets,
)

GIB = 1 << 30


def _footprint() -> ResourceFootprint:
    return ResourceFootprint(ram_bytes=GIB, vram_bytes=GIB, cpu_threads=1)


def _budgets(max_resident: int = 3) -> WarmBudgets:
    return WarmBudgets(max_resident, 8 * GIB, 8 * GIB, 8)


class _HeldLease:
    def __init__(self, owner: _Leases) -> None:
        self._owner = owner
        self.released = False

    def release(self) -> None:
        if not self.released:
            self.released = True
            with self._owner.guard:
                self._owner.held -= 1


class _Leases:
    """Host-lease double: counts holders, so two concurrent holders are a visible defect."""

    def __init__(self) -> None:
        self.guard = threading.Lock()
        self.held = 0
        self.acquired = 0
        self.overlaps = 0
        self.deadlines: list[float | None] = []

    def acquire(self, *, deadline: float | None = None) -> _HeldLease:
        with self.guard:
            self.deadlines.append(deadline)
            self.acquired += 1
            self.held += 1
            if self.held > 1:
                self.overlaps += 1
        return _HeldLease(self)

    async def acquire_async(self) -> _HeldLease:
        return self.acquire()

    def peers_ready(self) -> bool:
        return True

    def contended(self) -> bool:
        return False


def _manager(leases: _Leases | None = None, grace: float = 30.0, **kwargs: Any) -> ResourceManager:
    return ResourceManager(
        allow_warm_pool=True,
        idle_grace_seconds=grace,
        budgets=kwargs.pop("budgets", _budgets()),
        shared_gpu=None if leases is None else SharedGpu(leases=leases, poll_seconds=0.01),
    )


def _in_thread(function: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            outcome["value"] = function()
        except BaseException as error:
            outcome["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, outcome


def _wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    limit = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < limit, "condition not reached"
        time.sleep(0.005)


def test_a_warm_resource_stays_leasable_while_another_starts() -> None:
    gate = threading.Event()
    manager = _manager(_Leases())
    manager.register("a", start=lambda: None, stop=lambda: None, footprint=_footprint())
    manager.register("b", start=lambda: gate.wait(10), stop=lambda: None, footprint=_footprint())
    try:
        manager.acquire("a").release()
        starting, started = _in_thread(lambda: manager.acquire("b"))
        _wait_for(lambda: manager.snapshot()["b"][0] is ResourceState.STARTING)
        warm, leased = _in_thread(lambda: manager.acquire("a").release())
        warm.join(2)
        # N2: the warm record never waits for the other record's start.
        assert not warm.is_alive() and "error" not in leased
        assert manager.snapshot()["b"][0] is ResourceState.STARTING
        gate.set()
        starting.join(5)
        started["value"].release()
    finally:
        gate.set()
        manager.close()


def test_each_caller_starts_with_its_own_arguments_and_waits_within_its_own_bounds() -> None:
    gate = threading.Event()
    calls: list[str] = []

    def start(label: str, *, fail: bool = False) -> Callable[[], None]:
        def run() -> None:
            calls.append(label)
            gate.wait(10)
            if fail:
                raise RuntimeError(f"{label} start failed")

        return run

    manager = _manager()
    manager.register("m", start=start("registered"), stop=lambda: None, footprint=_footprint())
    first, first_out = _in_thread(lambda: manager.acquire("m", start=start("A")))
    try:
        _wait_for(lambda: calls == ["A"])
        cancel = threading.Event()
        waiter, waited = _in_thread(
            lambda: manager.acquire("m", start=start("B"), cancel=cancel, poll_seconds=0.01)
        )
        cancel.set()
        waiter.join(2)
        assert isinstance(waited.get("error"), ResourceWaitError)
        assert waited["error"].reason == "cancelled"
        with pytest.raises(ResourceWaitError) as late:
            manager.acquire("m", start=start("C"), deadline=time.monotonic() + 0.05)
        assert late.value.reason == "deadline"
        # Neither waiter replaced the starter's arguments or started anything itself.
        assert calls == ["A"] and manager.snapshot()["m"] == (ResourceState.STARTING, 0)
        gate.set()
        first.join(5)
        first_out["value"].release()
        assert calls == ["A"]
    finally:
        gate.set()
        manager.close()


def test_a_waiter_starts_with_its_own_arguments_after_the_starter_fails() -> None:
    gate = threading.Event()
    calls: list[str] = []

    def failing() -> None:
        calls.append("A")
        gate.wait(10)
        raise RuntimeError("A start failed")

    manager = _manager()
    manager.register(
        "m", start=lambda: None, stop=lambda: calls.append("stop"), footprint=_footprint()
    )
    first, first_out = _in_thread(lambda: manager.acquire("m", start=failing))
    _wait_for(lambda: calls == ["A"])
    second, second_out = _in_thread(lambda: manager.acquire("m", start=lambda: calls.append("B")))
    time.sleep(0.05)
    gate.set()
    first.join(5)
    second.join(5)
    try:
        assert str(first_out["error"]) == "A start failed"
        assert calls == ["A", "stop", "B"]
        second_out["value"].release()
        assert manager.snapshot()["m"] == (ResourceState.RUNNING, 0)
    finally:
        manager.close()


def test_the_host_lease_wait_is_bounded_by_the_callers_deadline() -> None:
    leases = _Leases()
    manager = _manager(leases)
    manager.register("m", start=lambda: None, stop=lambda: None, footprint=_footprint())
    deadline = time.monotonic() + 30
    manager.acquire("m", deadline=deadline).release()
    assert leases.deadlines == [deadline]
    manager.close()


def test_a_failed_idle_stop_keeps_the_host_lease_and_the_next_lease_reaps_it() -> None:
    leases = _Leases()
    attempts: list[str] = []
    outcomes = iter(["fail", "ok", "fail", "fail", "ok"])

    def stop() -> None:
        outcome = next(outcomes)
        attempts.append(outcome)
        if outcome == "fail":
            raise RuntimeError("process still alive")

    manager = _manager(leases, grace=0.02)
    manager.register("m", start=lambda: None, stop=stop, footprint=_footprint())
    try:
        manager.acquire("m").release()
        _wait_for(lambda: manager.snapshot()["m"][0] is ResourceState.STOP_FAILED)
        # The unreaped process may still hold VRAM: the host lease stays held.
        assert leases.held == 1
        lease = manager.acquire("m")
        # The reap retry succeeded, released the old lease and the restart took a new one.
        assert attempts == ["fail", "ok"] and leases.acquired == 2 and leases.held == 1
        lease.release()
        _wait_for(lambda: manager.snapshot()["m"][0] is ResourceState.STOP_FAILED)
        with pytest.raises(ResourceLifecycleError, match="reap retry failed"):
            manager.acquire("m")
        assert manager.snapshot()["m"] == (ResourceState.STOP_FAILED, 0) and leases.held == 1
    finally:
        manager.close()
    assert attempts == ["fail", "ok", "fail", "fail", "ok"]
    assert manager.snapshot()["m"] == (ResourceState.STOPPED, 0) and leases.held == 0


def test_close_waits_for_a_start_in_flight_then_stops_it() -> None:
    gate = threading.Event()
    log: list[str] = []
    leases = _Leases()
    manager = _manager(leases)
    manager.register(
        "m",
        start=lambda: (log.append("start"), gate.wait(10)),
        stop=lambda: log.append("stop"),
        footprint=_footprint(),
    )
    starting, started = _in_thread(lambda: manager.acquire("m"))
    _wait_for(lambda: log == ["start"])
    closing, closed = _in_thread(manager.close)
    time.sleep(0.05)
    assert closing.is_alive()
    gate.set()
    starting.join(5)
    closing.join(5)
    assert "error" not in closed and log == ["start", "stop"]
    assert manager.snapshot()["m"] == (ResourceState.STOPPED, 0) and leases.held == 0
    started["value"].release()


@pytest.mark.parametrize("seed", range(6))
def test_stress_transitions_never_overlap_and_close_releases_everything(seed: int) -> None:
    """Invariant: per resource, callbacks never overlap and a start always follows a stop;
    at most one host lease is held; after ``close`` every resource is stopped, lease free."""

    leases = _Leases()
    rng = random.Random(seed)
    failures = threading.Event()
    failures.set()
    busy: dict[str, bool] = {}
    history: dict[str, list[str]] = {}
    violations: list[str] = []
    guard = threading.Lock()

    def callback(name: str, kind: str, fail_rate: float) -> Callable[[], None]:
        def run() -> None:
            with guard:
                if busy.get(name):
                    violations.append(f"overlap:{name}")
                busy[name] = True
                if kind == "start" and history[name][-1:] == ["start"]:
                    violations.append(f"double start:{name}")
                history[name].append(kind)
                fail = failures.is_set() and rng.random() < fail_rate
            time.sleep(rng.random() * 0.003)
            with guard:
                busy[name] = False
            if fail:
                raise RuntimeError(f"{kind} failed")

        return run

    manager = _manager(leases, grace=0.005, budgets=_budgets(max_resident=2))
    names = ("a", "b", "c")
    for name in names:
        history[name] = []
        manager.register(
            name,
            start=callback(name, "start", 0.15),
            stop=callback(name, "stop", 0.15),
            footprint=_footprint(),
        )

    def worker(worker_seed: int) -> None:
        local = random.Random(worker_seed)
        for _ in range(40):
            name = local.choice(names)
            try:
                lease = manager.acquire(name, deadline=time.monotonic() + 2)
            except (RuntimeError, ResourceLifecycleError):
                continue
            time.sleep(local.random() * 0.002)
            with suppress(RuntimeError, ResourceLifecycleError):
                lease.release()

    threads = [threading.Thread(target=worker, args=(seed * 10 + i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not any(thread.is_alive() for thread in threads)
    failures.clear()
    manager.close()
    assert violations == [] and leases.overlaps == 0
    assert all(state is ResourceState.STOPPED for state, _ in manager.snapshot().values())
    assert leases.held == 0


def _run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def test_async_a_warm_resource_stays_leasable_while_another_starts() -> None:
    async def scenario() -> list[str]:
        gate = asyncio.Event()
        log: list[str] = []
        manager = AsyncResourceManager(
            allow_warm_pool=True,
            idle_grace_seconds=30,
            budgets=_budgets(),
            shared_gpu=SharedGpu(leases=_Leases(), poll_seconds=0.01),
        )

        async def slow() -> None:
            log.append("start:b")
            await gate.wait()

        await manager.register("a", start=lambda: None, stop=lambda: None, footprint=_footprint())
        await manager.register("b", start=slow, stop=lambda: None, footprint=_footprint())
        await (await manager.acquire("a")).release()
        starting = asyncio.create_task(manager.acquire("b"))
        while log != ["start:b"]:
            await asyncio.sleep(0.001)
        await asyncio.wait_for((await manager.acquire("a")).release(), timeout=2)
        log.append("leased:a")
        gate.set()
        await (await starting).release()
        await manager.aclose()
        return log

    assert _run(scenario()) == ["start:b", "leased:a"]


def test_async_waiters_use_their_own_start_and_a_failed_stop_is_reaped_on_acquire() -> None:
    async def scenario() -> tuple[list[str], dict[str, tuple[ResourceState, int]]]:
        gate = asyncio.Event()
        log: list[str] = []
        stops = iter(["fail", "ok"])
        manager = AsyncResourceManager(
            allow_warm_pool=True, idle_grace_seconds=0.01, budgets=_budgets()
        )

        async def failing() -> None:
            log.append("A")
            await gate.wait()
            raise RuntimeError("A start failed")

        def stop() -> None:
            outcome = next(stops, "ok")
            log.append(f"stop:{outcome}")
            if outcome == "fail":
                raise RuntimeError("stop failed")

        await manager.register("m", start=lambda: None, stop=stop, footprint=_footprint())
        first = asyncio.create_task(manager.acquire("m", start=failing))
        while log != ["A"]:
            await asyncio.sleep(0.001)
        second = asyncio.create_task(manager.acquire("m", start=lambda: log.append("B")))
        await asyncio.sleep(0.01)
        gate.set()
        with pytest.raises(ResourceLifecycleError, match="cleanup also failed"):
            await first
        # The cleanup failed, so the waiter reaps the record before its own start.
        await (await second).release()
        while (await manager.snapshot())["m"][0] is not ResourceState.STOPPED:
            await asyncio.sleep(0.005)
        await manager.aclose()
        return log, await manager.snapshot()

    log, snapshot = _run(scenario())
    assert log == ["A", "stop:fail", "stop:ok", "B", "stop:ok"]
    assert snapshot == {"m": (ResourceState.STOPPED, 0)}
