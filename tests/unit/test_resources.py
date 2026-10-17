from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from image_correction.resources import (
    AsyncResourceManager,
    ResourceManager,
    ResourceState,
    WeeLLMRamCacheLinkError,
    weellm_ram_cache_bytes,
    weellm_ram_cache_fits,
)


def test_weellm_ram_cache_counts_each_weight_file_once_and_bounds_the_budget(
    project_tmp: Path,
) -> None:
    snapshot = project_tmp / "snapshot"
    (snapshot / "vae").mkdir(parents=True)
    (snapshot / "vae" / "model.safetensors").write_bytes(b"v" * 100)
    (snapshot / "text_encoder.GGUF").write_bytes(b"t" * 30)
    (snapshot / "config.json").write_bytes(b"c" * 1_000)
    transformer = project_tmp / "transformer.gguf"
    transformer.write_bytes(b"x" * 7)
    # A file inside a listed directory and listed again is counted once; non-weight
    # files are not counted.
    paths = (snapshot, snapshot / "vae" / "model.safetensors", transformer)
    assert weellm_ram_cache_bytes(paths) == 137
    # B3: the budget is integer bytes (pre-B3 a GiB float).
    assert weellm_ram_cache_fits(paths, 137)
    assert not weellm_ram_cache_fits(paths, 136)


def _weight_tree(root: Path) -> Path:
    (root / "snapshot" / "vae").mkdir(parents=True)
    (root / "snapshot" / "vae" / "model.safetensors").write_bytes(b"v" * 10)
    (root / "outside").mkdir()
    (root / "outside" / "big.safetensors").write_bytes(b"b" * 50)
    return root / "snapshot"


@pytest.mark.parametrize("link", ["islink", "isjunction"])
@pytest.mark.parametrize("target", ["root", "directory", "file"])
def test_weellm_ram_cache_refuses_a_linked_path_by_the_link_checks(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, link: str, target: str
) -> None:
    # The link checks are mocked so every platform runs the refusal, including Windows
    # without symlink privilege.
    snapshot = _weight_tree(project_tmp)
    linked = {
        "root": snapshot,
        "directory": snapshot / "vae",
        "file": snapshot / "vae" / "model.safetensors",
    }[target]
    assert weellm_ram_cache_bytes((snapshot,)) == 10
    real = getattr(os.path, link)
    monkeypatch.setattr(os.path, link, lambda path: Path(path) == linked or real(path))
    with pytest.raises(WeeLLMRamCacheLinkError, match="refuses a linked path"):
        weellm_ram_cache_bytes((snapshot,))
    with pytest.raises(WeeLLMRamCacheLinkError):
        weellm_ram_cache_fits((linked,), 1.0)


@pytest.mark.parametrize("kind", ["file_symlink", "directory_symlink", "junction"])
def test_weellm_ram_cache_refuses_a_real_link(project_tmp: Path, kind: str) -> None:
    snapshot = _weight_tree(project_tmp)
    outside = project_tmp / "outside"
    try:
        if kind == "file_symlink":
            os.symlink(outside / "big.safetensors", snapshot / "linked.safetensors")
        elif kind == "directory_symlink":
            os.symlink(outside, snapshot / "linked", target_is_directory=True)
        else:
            if os.name != "nt":
                pytest.skip("junctions are a Windows directory link")
            import _winapi

            _winapi.CreateJunction(str(outside), str(snapshot / "linked"))
    except OSError as error:
        pytest.skip(f"this OS refused the link: {error}")
    with pytest.raises(WeeLLMRamCacheLinkError):
        weellm_ram_cache_bytes((snapshot,))


def test_sync_resource_starts_on_demand_and_stops_at_zero_leases() -> None:
    events: list[str] = []
    manager = ResourceManager()
    manager.register(
        "model",
        start=lambda: events.append("start"),
        stop=lambda: events.append("stop"),
    )

    first = manager.acquire("model")
    second = manager.acquire("model")
    first.release()
    assert manager.snapshot()["model"] == (ResourceState.RUNNING, 1)
    second.release()

    assert events == ["start", "stop"]
    assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)


def test_sync_context_cleans_up_after_error_and_release_is_idempotent() -> None:
    events: list[str] = []
    manager = ResourceManager()
    manager.register(
        "worker",
        start=lambda: events.append("start"),
        stop=lambda: events.append("stop"),
    )

    with pytest.raises(RuntimeError), manager.use("worker") as lease:
        lease.release()
        lease.release()
        raise RuntimeError("work failed")

    assert events == ["start", "stop"]
    assert manager.snapshot()["worker"] == (ResourceState.STOPPED, 0)


def test_close_stops_an_abandoned_sync_lease() -> None:
    events: list[str] = []
    manager = ResourceManager()
    manager.register(
        "server",
        start=lambda: events.append("start"),
        stop=lambda: events.append("stop"),
    )
    manager.acquire("server")

    manager.close()
    manager.close()

    assert events == ["start", "stop"]


def test_failed_stop_remains_visible_and_close_retries_cleanup() -> None:
    attempts = 0

    def stop() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("stop failed")

    manager = ResourceManager()
    manager.register("server", start=lambda: None, stop=stop)
    lease = manager.acquire("server")

    with pytest.raises(RuntimeError, match="stop failed"):
        lease.release()
    assert manager.snapshot()["server"] == (ResourceState.STOP_FAILED, 0)

    manager.close()
    assert attempts == 2
    assert manager.snapshot()["server"] == (ResourceState.STOPPED, 0)


def test_failed_start_runs_cleanup_and_remains_stopped() -> None:
    events: list[str] = []

    def start() -> None:
        events.append("start")
        raise RuntimeError("start failed")

    manager = ResourceManager()
    manager.register("model", start=start, stop=lambda: events.append("stop"))

    with pytest.raises(RuntimeError, match="start failed"):
        manager.acquire("model")

    assert events == ["start", "stop"]
    assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)


def test_warm_residency_is_rejected_without_an_approved_profile() -> None:
    with pytest.raises(ValueError):
        ResourceManager(allow_warm_pool=True)
    with pytest.raises(ValueError):
        ResourceManager(idle_grace_seconds=1)


def test_async_resource_cleans_up_after_cancellation() -> None:
    async def scenario() -> list[str]:
        events: list[str] = []
        manager = AsyncResourceManager()

        async def start() -> None:
            events.append("start")

        async def stop() -> None:
            events.append("stop")

        await manager.register("model", start=start, stop=stop)

        async def work() -> None:
            async with manager.use("model"):
                await asyncio.sleep(60)

        task = asyncio.create_task(work())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return events

    assert asyncio.run(scenario()) == ["start", "stop"]


def test_async_cancellation_waits_for_stop_to_finish() -> None:
    async def scenario() -> list[str]:
        events: list[str] = []
        manager = AsyncResourceManager()

        async def stop() -> None:
            await asyncio.sleep(0)
            events.append("stop-finished")

        await manager.register("model", start=lambda: None, stop=stop)

        async def work() -> None:
            async with manager.use("model"):
                await asyncio.sleep(60)

        task = asyncio.create_task(work())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return events

    assert asyncio.run(scenario()) == ["stop-finished"]


def test_async_timeout_releases_resource_before_propagating() -> None:
    async def scenario() -> list[str]:
        events: list[str] = []
        manager = AsyncResourceManager()
        await manager.register(
            "model",
            start=lambda: events.append("start"),
            stop=lambda: events.append("stop"),
        )
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                async with manager.use("model"):
                    await asyncio.sleep(60)
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return events

    assert asyncio.run(scenario()) == ["start", "stop"]


def test_async_release_cancellation_while_contended_cannot_leak_a_lease() -> None:
    async def scenario() -> list[str]:
        events: list[str] = []
        manager = AsyncResourceManager()
        await manager.register(
            "model",
            start=lambda: events.append("start"),
            stop=lambda: events.append("stop"),
        )
        lease = await manager.acquire("model")

        await manager._lock.acquire()
        release = asyncio.create_task(lease.release())
        await asyncio.sleep(0)
        release.cancel()
        manager._lock.release()

        with pytest.raises(asyncio.CancelledError):
            await release
        await lease.release()
        assert await manager.snapshot() == {"model": (ResourceState.STOPPED, 0)}
        return events

    assert asyncio.run(scenario()) == ["start", "stop"]


def test_async_close_stops_abandoned_lease() -> None:
    async def scenario() -> list[str]:
        events: list[str] = []
        manager = AsyncResourceManager()
        await manager.register(
            "worker",
            start=lambda: events.append("start"),
            stop=lambda: events.append("stop"),
        )
        await manager.acquire("worker")
        await manager.aclose()
        await manager.aclose()
        return events

    assert asyncio.run(scenario()) == ["start", "stop"]


def test_async_failed_stop_remains_visible_and_aclose_retries() -> None:
    async def scenario() -> tuple[int, dict[str, tuple[ResourceState, int]]]:
        attempts = 0
        manager = AsyncResourceManager()

        async def stop() -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("stop failed")

        await manager.register("model", start=lambda: None, stop=stop)
        lease = await manager.acquire("model")
        with pytest.raises(RuntimeError, match="stop failed"):
            await lease.release()
        assert await manager.snapshot() == {"model": (ResourceState.STOP_FAILED, 0)}

        await manager.aclose()
        return attempts, await manager.snapshot()

    attempts, snapshot = asyncio.run(scenario())
    assert attempts == 2
    assert snapshot == {"model": (ResourceState.STOPPED, 0)}


_Snapshot = dict[str, tuple[ResourceState, int]]


def test_close_settled_stops_the_rest_without_waiting_for_a_start_in_flight() -> None:
    async def scenario() -> tuple[
        list[str], tuple[str, ...], _Snapshot, tuple[str, ...], _Snapshot
    ]:
        events: list[str] = []
        gate = asyncio.Event()
        manager = AsyncResourceManager()

        async def slow_start() -> None:
            await gate.wait()
            events.append("start:slow")

        await manager.register("slow", start=slow_start, stop=lambda: events.append("stop:slow"))
        await manager.register(
            "fast",
            start=lambda: events.append("start:fast"),
            stop=lambda: events.append("stop:fast"),
        )
        await manager.acquire("fast")  # a lease nobody released
        starting = asyncio.create_task(manager.acquire("slow"))
        await asyncio.sleep(0.05)
        busy = await asyncio.wait_for(manager.close_settled(), 10.0)
        first = await manager.snapshot()
        gate.set()
        await asyncio.wait_for(starting, 10.0)
        again = await asyncio.wait_for(manager.close_settled(), 10.0)
        return events, busy, first, again, await manager.snapshot()

    events, busy, first, again, last = asyncio.run(scenario())
    assert busy == ("slow",)
    assert first == {"slow": (ResourceState.STARTING, 0), "fast": (ResourceState.STOPPED, 0)}
    assert events == ["start:fast", "stop:fast", "start:slow", "stop:slow"]
    assert again == ()
    assert last == {"slow": (ResourceState.STOPPED, 0), "fast": (ResourceState.STOPPED, 0)}
