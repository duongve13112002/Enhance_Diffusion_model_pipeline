"""R3-POLICY-CHOICES decision 320: the ``ResourceManager`` warm pool and its delayed stop.

Requirements: R-255 (execution profile), R-061 (resource lifecycle). A resource stays loaded
for the profile's idle grace only under explicit RAM, VRAM and CPU budgets; a late stop never
resurrects or double-stops it, and every exit path (failure, cancellation, close) stops it.
Bug classes: a warm pool without budgets; a stop timer that outlives a re-acquire; a stop that
runs twice or never; budgets summed wrongly; cleanup lost on cancellation.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import ExecutionSettings
from image_correction.resources import (
    AsyncResourceManager,
    ResourceFootprint,
    ResourceLifecycleError,
    ResourceManager,
    ResourceState,
    WarmBudgets,
    residency_from_execution,
)
from tests.config_factories import make_execution_settings

GIB = 1_073_741_824
GRACE = 0.05


def _budgets(**overrides: Any) -> WarmBudgets:
    values: dict[str, Any] = {
        "max_resident": 2,
        "ram_budget_bytes": 4 * GIB,
        "vram_budget_bytes": 6 * GIB,
        "cpu_threads_budget": 4,
    }
    return WarmBudgets(**(values | overrides))


def _footprint(**overrides: Any) -> ResourceFootprint:
    values: dict[str, Any] = {"ram_bytes": 2 * GIB, "vram_bytes": 3 * GIB, "cpu_threads": 2}
    return ResourceFootprint(**(values | overrides))


def _warm(**overrides: Any) -> ResourceManager:
    values: dict[str, Any] = {
        "allow_warm_pool": True,
        "idle_grace_seconds": GRACE,
        "budgets": _budgets(),
    }
    return ResourceManager(**(values | overrides))


class _Events:
    """Records lifecycle callbacks; ``stopped`` is set by every stop for bounded waits."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self.stopped = threading.Event()

    def start(self, name: str = "model") -> None:
        self.log.append(f"start:{name}")

    def stop(self, name: str = "model") -> None:
        self.log.append(f"stop:{name}")
        self.stopped.set()


def test_a_warm_pool_without_budgets_or_grace_is_refused() -> None:
    with pytest.raises(ValueError, match="budgets"):
        ResourceManager(allow_warm_pool=True, idle_grace_seconds=1)
    with pytest.raises(ValueError, match="positive idle_grace_seconds"):
        ResourceManager(allow_warm_pool=True, budgets=_budgets())
    with pytest.raises(ValueError, match="only a warm pool"):
        ResourceManager(idle_grace_seconds=1)
    with pytest.raises(ValueError, match="only a warm pool"):
        ResourceManager(budgets=_budgets())
    with pytest.raises(ValueError, match="finite"):
        ResourceManager(allow_warm_pool=True, idle_grace_seconds=float("nan"), budgets=_budgets())
    with pytest.raises(TypeError):
        ResourceManager(
            allow_warm_pool=1,  # type: ignore[arg-type]
            idle_grace_seconds=1,
            budgets=_budgets(),
        )


def test_a_warm_resource_must_declare_its_footprint() -> None:
    manager = _warm()
    with pytest.raises(ResourceLifecycleError, match="footprint"):
        manager.register("model", start=lambda: None, stop=lambda: None)


@pytest.mark.parametrize("field", ["ram_bytes", "cpu_threads"])
def test_a_footprint_and_budget_need_positive_exact_integers(field: str) -> None:
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match=field):
            _footprint(**{field: bad})
    budget_field = {"ram_bytes": "ram_budget_bytes", "cpu_threads": "cpu_threads_budget"}[field]
    with pytest.raises(ValueError, match=budget_field):
        _budgets(**{budget_field: 0})
    with pytest.raises(ValueError, match="max_resident"):
        _budgets(max_resident=0)


@given(
    rams=st.lists(st.integers(1, 10), max_size=5),
    vrams=st.lists(st.one_of(st.none(), st.integers(1, 10)), max_size=5),
    ram_budget=st.integers(1, 30),
    vram_budget=st.one_of(st.none(), st.integers(1, 30)),
    max_resident=st.integers(1, 5),
)
def test_property_budgets_admit_only_a_set_that_fits_every_limit(
    rams: list[int],
    vrams: list[int | None],
    ram_budget: int,
    vram_budget: int | None,
    max_resident: int,
) -> None:
    """Invariant: a set is admitted iff count, RAM, CPU threads and VRAM all fit."""

    items = [ResourceFootprint(r, v, 1) for r, v in zip(rams, vrams, strict=False)]
    budgets = WarmBudgets(max_resident, ram_budget, vram_budget, cpu_threads_budget=3)
    gpu = [v for v in (item.vram_bytes for item in items) if v is not None]
    expected = (
        len(items) <= max_resident
        and sum(item.ram_bytes for item in items) <= ram_budget
        and len(items) <= 3
        and (not gpu if vram_budget is None else sum(gpu) <= vram_budget)
    )
    assert budgets.admits(items) is expected


def test_a_released_resource_stays_loaded_then_stops_after_the_idle_grace() -> None:
    events = _Events()
    manager = _warm()
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())

    manager.acquire("model").release()
    assert events.log == ["start:model"]
    assert manager.snapshot()["model"] == (ResourceState.RUNNING, 0)
    assert events.stopped.wait(5)
    manager.close()
    assert events.log == ["start:model", "stop:model"]
    assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)


def test_an_acquire_inside_the_grace_reuses_the_loaded_resource_and_cancels_the_stop() -> None:
    events = _Events()
    manager = _warm(idle_grace_seconds=0.3)
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())

    manager.acquire("model").release()
    lease = manager.acquire("model")
    # The first timer must not stop a resource that is leased again.
    assert not events.stopped.wait(0.6)
    assert events.log == ["start:model"]
    assert manager.snapshot()["model"] == (ResourceState.RUNNING, 1)
    lease.release()
    assert events.stopped.wait(5)
    manager.close()
    assert events.log == ["start:model", "stop:model"]


def test_a_resource_over_the_budget_stops_at_once_instead_of_staying_warm() -> None:
    events = _Events()
    manager = _warm(budgets=_budgets(vram_budget_bytes=2 * GIB))
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())

    manager.acquire("model").release()
    assert events.log == ["start:model", "stop:model"]
    assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)


def test_the_budget_counts_every_running_resource() -> None:
    events = _Events()
    manager = _warm(idle_grace_seconds=60, budgets=_budgets(vram_budget_bytes=4 * GIB))
    for name in ("a", "b"):
        manager.register(
            name,
            start=lambda name=name: events.start(name),
            stop=lambda name=name: events.stop(name),
            footprint=_footprint(),
        )
    first = manager.acquire("a")
    # b would be the second 3 GiB resident beside a: it does not fit 4 GiB and stops at once.
    manager.acquire("b").release()
    assert events.log == ["start:a", "start:b", "stop:b"]
    first.release()
    assert manager.snapshot()["a"] == (ResourceState.RUNNING, 0)
    manager.close()
    assert events.log[-1] == "stop:a"


def test_close_cancels_the_timer_and_stops_a_warm_resource_exactly_once() -> None:
    events = _Events()
    manager = _warm(idle_grace_seconds=0.2)
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())

    manager.acquire("model").release()
    manager.close()
    assert not events.stopped.wait(0.5) or events.log.count("stop:model") == 1
    assert events.log == ["start:model", "stop:model"]


def test_a_failed_idle_stop_is_visible_and_close_stops_it_again() -> None:
    events = _Events()
    attempts: list[int] = []

    def stop() -> None:
        attempts.append(1)
        events.stopped.set()
        if len(attempts) == 1:
            raise RuntimeError("stop failed")

    manager = _warm()
    manager.register("model", start=events.start, stop=stop, footprint=_footprint())
    manager.acquire("model").release()
    assert events.stopped.wait(5)
    # The timer thread cannot raise to a caller; the state shows it and no lease is granted.
    deadline = threading.Event()
    for _ in range(200):
        if manager.snapshot()["model"][0] is ResourceState.STOP_FAILED:
            break
        deadline.wait(0.01)
    assert manager.snapshot()["model"] == (ResourceState.STOP_FAILED, 0)
    manager.close()
    assert len(attempts) == 2
    assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)


def test_a_failed_start_in_a_warm_pool_is_cleaned_up_and_never_armed() -> None:
    events = _Events()

    def start() -> None:
        events.start()
        raise RuntimeError("start failed")

    manager = _warm()
    manager.register("model", start=start, stop=events.stop, footprint=_footprint())
    with pytest.raises(RuntimeError, match="start failed"):
        manager.acquire("model")
    assert events.log == ["start:model", "stop:model"]
    assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)
    manager.close()
    assert events.log == ["start:model", "stop:model"]


def test_the_default_manager_still_stops_at_zero_leases() -> None:
    events = _Events()
    manager = ResourceManager()
    manager.register("model", start=events.start, stop=events.stop)
    manager.acquire("model").release()
    assert events.log == ["start:model", "stop:model"]


def _run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def _async_warm(**overrides: Any) -> AsyncResourceManager:
    values: dict[str, Any] = {
        "allow_warm_pool": True,
        "idle_grace_seconds": GRACE,
        "budgets": _budgets(),
    }
    return AsyncResourceManager(**(values | overrides))


def test_async_refuses_a_warm_pool_without_budgets_or_footprint() -> None:
    with pytest.raises(ValueError, match="budgets"):
        AsyncResourceManager(allow_warm_pool=True, idle_grace_seconds=1)

    async def scenario() -> None:
        manager = _async_warm()
        with pytest.raises(ResourceLifecycleError, match="footprint"):
            await manager.register("model", start=lambda: None, stop=lambda: None)

    _run(scenario())


def test_async_idle_stop_and_reacquire_inside_the_grace() -> None:
    async def scenario() -> list[str]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=0.3)

        async def start() -> None:
            log.append("start")

        async def stop() -> None:
            log.append("stop")

        await manager.register("model", start=start, stop=stop, footprint=_footprint())
        await (await manager.acquire("model")).release()
        assert await manager.snapshot() == {"model": (ResourceState.RUNNING, 0)}
        lease = await manager.acquire("model")
        await asyncio.sleep(0.6)
        assert log == ["start"]
        await lease.release()
        await asyncio.sleep(0.6)
        assert log == ["start", "stop"]
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        await manager.aclose()
        return log

    assert _run(scenario()) == ["start", "stop"]


def test_async_cancelled_holder_leaves_a_warm_resource_that_aclose_stops_once() -> None:
    async def scenario() -> list[str]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=60)

        async def start() -> None:
            log.append("start")

        async def stop() -> None:
            log.append("stop")

        await manager.register("model", start=start, stop=stop, footprint=_footprint())
        entered = asyncio.Event()

        async def work() -> None:
            async with manager.use("model"):
                entered.set()
                await asyncio.sleep(60)

        task = asyncio.create_task(work())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await manager.snapshot() == {"model": (ResourceState.RUNNING, 0)}
        await manager.aclose()
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return log

    assert _run(scenario()) == ["start", "stop"]


def test_async_failed_idle_stop_is_visible_and_aclose_retries_it() -> None:
    async def scenario() -> int:
        attempts: list[int] = []
        manager = _async_warm()

        async def stop() -> None:
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("stop failed")

        await manager.register("model", start=lambda: None, stop=stop, footprint=_footprint())
        await (await manager.acquire("model")).release()
        await asyncio.sleep(0.4)
        assert await manager.snapshot() == {"model": (ResourceState.STOP_FAILED, 0)}
        await manager.aclose()
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return len(attempts)

    assert _run(scenario()) == 2


def test_async_over_the_budget_stops_at_once() -> None:
    async def scenario() -> list[str]:
        log: list[str] = []
        manager = _async_warm(budgets=_budgets(ram_budget_bytes=GIB))

        async def stop() -> None:
            log.append("stop")

        await manager.register("model", start=lambda: None, stop=stop, footprint=_footprint())
        await (await manager.acquire("model")).release()
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return log

    assert _run(scenario()) == ["stop"]


def test_async_stop_idle_stops_only_a_running_member_without_a_lease() -> None:
    async def scenario() -> tuple[list[bool], list[str]]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=60)

        async def stop() -> None:
            log.append("stop")

        await manager.register("model", start=lambda: None, stop=stop, footprint=_footprint())
        answers = [await manager.stop_idle("model")]  # Stopped: nothing to do.
        lease = await manager.acquire("model")
        answers.append(await manager.stop_idle("model"))  # In use: left alone.
        assert await manager.snapshot() == {"model": (ResourceState.RUNNING, 1)}
        await lease.release()
        answers.append(await manager.stop_idle("model"))
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        answers.append(await manager.stop_idle("model"))  # Already stopped by the first call.
        await manager.aclose()
        return answers, log

    assert _run(scenario()) == ([False, False, True, False], ["stop"])


def test_async_stop_idle_waits_for_a_stop_in_flight_and_does_not_repeat_it() -> None:
    async def scenario() -> tuple[list[bool], list[str]]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=60)
        entered, gate = asyncio.Event(), asyncio.Event()

        async def stop() -> None:
            entered.set()
            await gate.wait()
            log.append("stop")

        await manager.register("model", start=lambda: None, stop=stop, footprint=_footprint())
        await (await manager.acquire("model")).release()
        first = asyncio.create_task(manager.stop_idle("model"))
        await entered.wait()
        second = asyncio.create_task(manager.stop_idle("model"))
        await asyncio.sleep(0.05)
        assert not second.done()
        gate.set()
        answers = [await first, await second]
        await manager.aclose()
        return answers, log

    assert _run(scenario()) == ([True, False], ["stop"])


def test_async_stop_idle_raises_a_failed_stop_and_keeps_the_member_failed() -> None:
    async def scenario() -> list[str]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=60)
        attempts: list[int] = []

        async def stop() -> None:
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("stop failed")
            log.append("stop")

        await manager.register("model", start=lambda: None, stop=stop, footprint=_footprint())
        await (await manager.acquire("model")).release()
        with pytest.raises(RuntimeError, match="stop failed"):
            await manager.stop_idle("model")
        assert await manager.snapshot() == {"model": (ResourceState.STOP_FAILED, 0)}
        # A failed member is not "idle": only acquire or aclose reap it.
        assert await manager.stop_idle("model") is False
        await manager.aclose()
        return log

    assert _run(scenario()) == ["stop"]


def test_async_acquire_running_leases_only_a_running_member_and_never_starts_one() -> None:
    async def scenario() -> tuple[list[bool], list[str], list[Any]]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=0.3)

        async def start() -> None:
            log.append("start")

        async def stop() -> None:
            log.append("stop")

        await manager.register("model", start=start, stop=stop, footprint=_footprint())
        leased = [await manager.acquire_running("model") is not None]  # Stopped: not started.
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        await (await manager.acquire("model")).release()  # Running, idle timer armed.
        lease = await manager.acquire_running("model")
        leased.append(lease is not None)
        assert await manager.snapshot() == {"model": (ResourceState.RUNNING, 1)}
        # The lease cancelled the idle timer: the grace passes and the member is still loaded.
        await asyncio.sleep(0.6)
        states = [await manager.snapshot()]
        assert lease is not None
        await lease.release()
        await asyncio.sleep(0.6)
        states.append(await manager.snapshot())
        await manager.aclose()
        return leased, log, states

    leased, log, states = _run(scenario())
    assert leased == [False, True]
    assert log == ["start", "stop"]
    assert states == [{"model": (ResourceState.RUNNING, 1)}, {"model": (ResourceState.STOPPED, 0)}]


def test_async_acquire_running_does_not_wait_for_a_start_or_a_stop_in_flight() -> None:
    async def scenario() -> tuple[list[bool], list[str]]:
        log: list[str] = []
        manager = _async_warm(idle_grace_seconds=60)
        starting, start_gate = asyncio.Event(), asyncio.Event()
        stopping, stop_gate = asyncio.Event(), asyncio.Event()

        async def start() -> None:
            starting.set()
            await start_gate.wait()
            log.append("start")

        async def stop() -> None:
            stopping.set()
            await stop_gate.wait()
            log.append("stop")

        await manager.register("model", start=start, stop=stop, footprint=_footprint())
        loading = asyncio.create_task(manager.acquire("model"))
        await starting.wait()
        answers = [await asyncio.wait_for(manager.acquire_running("model"), 1.0) is not None]
        start_gate.set()
        await (await loading).release()
        evicting = asyncio.create_task(manager.stop_idle("model"))
        await stopping.wait()
        answers.append(await asyncio.wait_for(manager.acquire_running("model"), 1.0) is not None)
        stop_gate.set()
        assert await evicting is True
        await manager.aclose()
        return answers, log

    assert _run(scenario()) == ([False, False], ["start", "stop"])


def test_async_acquire_running_refuses_an_unknown_member() -> None:
    async def scenario() -> None:
        with pytest.raises(ResourceLifecycleError, match="Unknown"):
            await _async_warm().acquire_running("missing")

    _run(scenario())


def _execution(**overrides: Any) -> ExecutionSettings:
    pool = {
        "approval_decision": "320",
        "profile_label": "warm-test",
        "max_resident_workers": 2,
        "ram_budget_bytes": 4 * GIB,
        "vram_budget_bytes": 6 * GIB,
        "cpu_threads_budget": 4,
        "shared_gpu_residency": "refuse",
        "contention_poll_seconds": None,
    }
    values: dict[str, Any] = {
        "resource_residency": "warm_pool",
        "idle_grace_seconds": 30,
        "allow_warm_pool": True,
        "warm_pool": pool | overrides.pop("pool", {}),
    }
    return make_execution_settings(**(values | overrides))


def test_the_profile_residency_builds_the_manager_it_describes() -> None:
    off = make_execution_settings()
    assert off.resource_residency == "unload_when_idle" and off.warm_pool is None
    assert off.model_dump(mode="json")["warm_pool"] is None
    assert residency_from_execution(off) == {
        "allow_warm_pool": False,
        "idle_grace_seconds": 0,
        "budgets": None,
        "shared_gpu": None,
    }
    warm = _execution()
    kwargs = residency_from_execution(warm)
    assert kwargs["idle_grace_seconds"] == 30
    assert kwargs["budgets"] == _budgets()
    # The non-default override reaches the manager: a 30 s grace and a resident cap of two.
    manager = ResourceManager(**kwargs)
    events = _Events()
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
    manager.acquire("model").release()
    assert manager.snapshot()["model"] == (ResourceState.RUNNING, 0)
    manager.close()
    assert events.log == ["start:model", "stop:model"]


def test_the_runtime_follows_resource_residency_and_the_permission_only_gates() -> None:
    # R3-CONFIG-EFFECT-FOLLOWUP Batch 5: ``resource_residency`` drives the pool, as for the
    # editor and SAM; ``allow_warm_pool`` is the load-time permission (320(2)). The copies
    # skip validation only to show which key the runtime reads.
    warm = _execution().model_copy(update={"allow_warm_pool": False})
    assert residency_from_execution(warm)["allow_warm_pool"] is True
    off = make_execution_settings().model_copy(update={"allow_warm_pool": True})
    assert residency_from_execution(off)["allow_warm_pool"] is False


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"allow_warm_pool": False}, "allow_warm_pool must equal"),
        ({"idle_grace_seconds": 0}, "positive if and only if"),
        ({"warm_pool": None}, "warm_pool block is present"),
        (
            {"pool": {"shared_gpu_residency": "allow", "contention_poll_seconds": 1.0}},
            "requires gpu_sharing host_lease",
        ),
        ({"pool": {"vram_budget_bytes": 0}}, "vram_budget_bytes"),
        ({"pool": {"ram_budget_bytes": None}}, "ram_budget_bytes"),
        ({"pool": {"approval_decision": "not a decision"}}, "approval_decision"),
    ],
)
def test_the_profile_refuses_an_incoherent_warm_choice(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _execution(**overrides)


def test_an_unload_profile_cannot_carry_a_warm_block() -> None:
    with pytest.raises(ValueError, match="warm_pool block is present"):
        make_execution_settings(warm_pool=_execution().warm_pool)
