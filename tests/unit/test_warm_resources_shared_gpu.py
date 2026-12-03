"""R3-POLICY-CHOICES decision 320(2): an execution warm pool on a shared GPU.

Requirements: R-255, R-061. A pool that shares its GPUs through ``host_lease`` is allowed
only with ``shared_gpu_residency: allow``; it holds the host lease while a pooled resource is
loaded, stays warm only beside peers that write ``gpu-lease/4`` waiter markers, and stops the
resource (then releases the lease) as soon as another holder waits. Bug classes: a lease
held after the stop, a lease released before the unload, a peer starving behind a warm holder,
a probe failure read as "no contention", an allow profile without a lease.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import ExecutionSettings, GpuSharingSettings
from image_correction.gpu_lease import (
    EXECUTION_LEASE_LABEL,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
)
from image_correction.paths import ProjectPaths
from image_correction.resources import (
    AsyncResourceManager,
    ResourceFootprint,
    ResourceLifecycleError,
    ResourceManager,
    ResourceState,
    SharedGpu,
    WarmBudgets,
    residency_from_execution,
)
from tests.config_factories import make_execution_settings

GIB = 1_073_741_824
HOST_SET = (
    "schema_version: host-resources/1\nlease_directory: ./.tmp/leases\n"
    "gpus:\n- {id: 0, vram_total_bytes: 8589934592}\nmembers:\n"
    "- {profile: ./configs/a.yaml, kind: sam3, service_id: null}\n"
    "- {profile: ./configs/b.yaml, kind: editor, service_id: sdxl}\n"
    "- {profile: ./configs/c.yaml, kind: vlm, service_id: null}\n"
)
PEERS = (("editor", "b.yaml", "sdxl"), ("sam3", "a.yaml", None), ("vlm", "c.yaml", None))


def _wait_until(predicate: Callable[[], object], seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")


def _root(project_tmp: Path) -> Path:
    root = project_tmp / "root"
    (root / "configs" / "hosts").mkdir(parents=True)
    (root / "configs" / "hosts" / "h.yaml").write_text(HOST_SET, encoding="utf-8")
    return root


def _sharing(**overrides: Any) -> GpuSharingSettings:
    values: dict[str, Any] = {
        "mode": "host_lease",
        "lease_directory": "./.tmp/leases",
        "lease_timeout_seconds": 5.0,
        "host_service_set": "configs/hosts/h.yaml",
    }
    return GpuSharingSettings(**(values | overrides))


def _execution(sharing: GpuSharingSettings | None = None, **pool: Any) -> ExecutionSettings:
    shared = sharing is not None
    block = {
        "approval_decision": "320",
        "profile_label": "shared-test",
        "max_resident_workers": 2,
        "ram_budget_bytes": 4 * GIB,
        "vram_budget_bytes": 6 * GIB,
        "cpu_threads_budget": 4,
        "shared_gpu_residency": "allow" if shared else "refuse",
        "contention_poll_seconds": 0.02 if shared else None,
    }
    return make_execution_settings(
        resource_residency="warm_pool",
        idle_grace_seconds=30,
        allow_warm_pool=True,
        warm_pool=block | pool,
        gpu_sharing=sharing,
    )


def _peer(root: Path, label: str, timeout: float = 5.0) -> GpuLeaseManager:
    directory = root / ".tmp" / "leases"
    return GpuLeaseManager(GpuLeasePolicy("host_lease", directory, timeout, label=label))


def _peer_labels(root: Path) -> tuple[str, ...]:
    from image_correction.host_service_set import lease_participant_label

    return tuple(
        lease_participant_label(root, root / "configs" / name, kind, route)
        for kind, name, route in PEERS
    )


@pytest.fixture(autouse=True)
def _fake_host_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction import host_service_set

    monkeypatch.setattr(
        host_service_set,
        "_load_member_claim",
        lambda _root, _member: (_sharing(), frozenset({0}), None),
    )


def _publish_peers(
    root: Path, request: pytest.FixtureRequest, *, labels: tuple[str, ...] | None = None
) -> None:
    for label in _peer_labels(root) if labels is None else labels:
        peer = _peer(root, label)
        request.addfinalizer(peer.retract_protocol)
        peer.publish_protocol()


def _footprint() -> ResourceFootprint:
    return ResourceFootprint(ram_bytes=2 * GIB, vram_bytes=3 * GIB, cpu_threads=2)


class _Events:
    def __init__(self, fail_start: bool = False) -> None:
        self.log: list[str] = []
        self.fail_start = fail_start

    def start(self) -> None:
        self.log.append("start")
        if self.fail_start:
            raise RuntimeError("start failed")

    def stop(self) -> None:
        self.log.append("stop")


def _held(shared: SharedGpu) -> list[int]:
    manager = shared.leases.manager  # type: ignore[attr-defined]
    return list(manager.snapshot()["held_gpu_ids"])


def _build(root: Path, **pool: Any) -> tuple[dict[str, Any], SharedGpu]:
    kwargs = residency_from_execution(_execution(_sharing(), **pool), ProjectPaths(root))
    shared = kwargs["shared_gpu"]
    assert isinstance(shared, SharedGpu)
    return kwargs, shared


class _Waiter:
    """A competing service: one blocking acquire of GPU 0 on a thread."""

    def __init__(self, waiting: GpuLeaseManager) -> None:
        self.acquired = threading.Event()
        self.error: BaseException | None = None
        self._manager = waiting
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self._manager.acquire((0,)).release()
            self.acquired.set()
        except BaseException as error:
            self.error = error

    def join(self) -> None:
        self._thread.join(timeout=10)
        assert not self._thread.is_alive()


def test_config_accepts_allow_under_host_lease() -> None:
    settings = _execution(_sharing())
    assert settings.warm_pool is not None
    assert settings.warm_pool.shared_gpu_residency == "allow"
    assert settings.gpu_sharing is not None and settings.gpu_sharing.mode == "host_lease"


@pytest.mark.parametrize(
    ("sharing", "pool", "message"),
    [
        (
            _sharing(),
            {"shared_gpu_residency": "refuse", "contention_poll_seconds": None},
            "warm_pool_shared_gpu_refused",
        ),
        (
            None,
            {"shared_gpu_residency": "allow", "contention_poll_seconds": 1.0},
            "requires gpu_sharing host_lease",
        ),
        (
            _sharing(lease_timeout_seconds=1.0),
            {"contention_poll_seconds": 1.0},
            "shorter than the GPU lease timeout",
        ),
        (_sharing(host_service_set=None), {}, "requires a host_service_set"),
    ],
)
def test_config_refuses_an_incoherent_shared_choice(
    sharing: GpuSharingSettings | None, pool: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _execution(sharing, **pool)


def test_config_refuses_sharing_without_a_warm_pool_or_dedicated_mode() -> None:
    with pytest.raises(ValidationError, match="host_lease for a warm pool"):
        make_execution_settings(gpu_sharing=_sharing())
    dedicated = _sharing(mode="dedicated", lease_timeout_seconds=None)
    with pytest.raises(ValidationError, match="host_lease for a warm pool"):
        _execution(dedicated)


def test_a_non_default_poll_reaches_the_shared_policy(project_tmp: Path) -> None:
    root = _root(project_tmp)
    kwargs, shared = _build(root, contention_poll_seconds=0.25)
    assert shared.poll_seconds == 0.25
    assert shared.leases.peer_labels == tuple(sorted(_peer_labels(root)))
    pattern = f"protocol-v4-{EXECUTION_LEASE_LABEL}.*"
    directory = root / ".tmp" / "leases"
    assert not tuple(directory.glob(pattern))
    with ResourceManager(**kwargs) as manager:
        manager.start()
        (marker,) = directory.glob(pattern)
    assert not marker.exists()


def test_an_allow_pool_needs_project_paths_and_a_shared_manager_needs_a_warm_pool() -> None:
    with pytest.raises(ResourceLifecycleError, match="project paths"):
        residency_from_execution(_execution(_sharing()))
    unused = SharedGpu(leases=_NeverContended(), poll_seconds=0.1)
    with pytest.raises(ValueError, match="warm pool only"):
        ResourceManager(shared_gpu=unused)
    with pytest.raises(ValueError, match="finite and positive"):
        SharedGpu(leases=_NeverContended(), poll_seconds=0)


def test_an_idle_warm_resource_yields_the_gpu_to_a_waiting_peer(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request)
    kwargs, shared = _build(root)
    events = _Events()
    held_at_stop: list[list[int]] = []
    manager = ResourceManager(**kwargs)
    manager.register(
        "model",
        start=events.start,
        stop=lambda: (events.stop(), held_at_stop.append(_held(shared)))[0],
        footprint=_footprint(),
    )
    try:
        manager.acquire("model").release()
        assert manager.snapshot()["model"] == (ResourceState.RUNNING, 0)
        assert _held(shared) == [0]
        waiter = _Waiter(_peer(root, "editor"))
        waiter.join()
        assert waiter.acquired.is_set() and waiter.error is None
        # The unload ran while the lease was still held; the release followed it.
        assert events.log == ["start", "stop"] and held_at_stop == [[0]]
        assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)
        assert _held(shared) == []
        manager.acquire("model").release()
        assert events.log == ["start", "stop", "start"]
    finally:
        manager.close()
    assert _held(shared) == []


def test_an_async_idle_warm_resource_yields_the_gpu_to_a_waiting_peer(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request)
    kwargs, shared = _build(root)
    events = _Events()

    async def scenario() -> None:
        manager = AsyncResourceManager(**kwargs)
        await manager.register(
            "model", start=events.start, stop=events.stop, footprint=_footprint()
        )
        try:
            await (await manager.acquire("model")).release()
            assert (await manager.snapshot())["model"] == (ResourceState.RUNNING, 0)
            assert _held(shared) == [0]
            waiter = _Waiter(_peer(root, "editor"))
            await asyncio.to_thread(waiter.join)
            assert waiter.acquired.is_set()
            assert (await manager.snapshot())["model"] == (ResourceState.STOPPED, 0)
        finally:
            await manager.aclose()

    asyncio.run(scenario())
    assert events.log == ["start", "stop"] and _held(shared) == []


def test_a_busy_resource_keeps_the_gpu_and_yields_when_it_drains(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request)
    kwargs, shared = _build(root)
    events = _Events()
    manager = ResourceManager(**kwargs)
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
    try:
        lease = manager.acquire("model")
        waiter = _Waiter(_peer(root, "editor"))
        _wait_until(lambda: shared.leases.contended())
        time.sleep(0.1)
        assert manager.snapshot()["model"] == (ResourceState.RUNNING, 1)
        assert not waiter.acquired.is_set()
        lease.release()
        waiter.join()
        assert waiter.acquired.is_set() and events.log == ["start", "stop"]
    finally:
        manager.close()


def test_a_peer_without_the_marker_protocol_refuses_warmth(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request, labels=("editor", "sam3"))
    kwargs, shared = _build(root)
    events = _Events()
    manager = ResourceManager(**kwargs)
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
    try:
        manager.acquire("model").release()
        # The vlm peer never published a declaration: stop at once and free the GPU.
        assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)
        assert _held(shared) == [] and events.log == ["start", "stop"]
    finally:
        manager.close()


def test_legacy_peer_keeps_a_shared_resource_cold(
    project_tmp: Path, request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request)
    kwargs, shared = _build(root)
    legacy = shared.leases.manager.policy.directory / "protocol-editor"
    legacy.write_bytes(b"gpu-lease/2\n")
    events = _Events()
    manager = ResourceManager(**kwargs)
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
    try:
        manager.acquire("model").release()
        assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)
        assert _held(shared) == [] and events.log == ["start", "stop"]
        assert "reason=warm_refused_legacy_declaration declaration=protocol-editor" in caplog.text
        assert legacy.read_bytes() == b"gpu-lease/2\n"
    finally:
        manager.close()


def test_a_warm_pool_stays_loaded_without_contention_until_the_grace_ends(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request)
    kwargs, shared = _build(root)
    kwargs["idle_grace_seconds"] = 0.3
    events = _Events()
    manager = ResourceManager(**kwargs)
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
    try:
        manager.acquire("model").release()
        time.sleep(0.1)
        assert manager.snapshot()["model"] == (ResourceState.RUNNING, 0)
        _wait_until(lambda: events.log == ["start", "stop"])
        _wait_until(lambda: _held(shared) == [])
    finally:
        manager.close()


class _NeverContended:
    def acquire(self, *, deadline: float | None = None) -> Any:
        raise AssertionError("not used")

    async def acquire_async(self) -> Any:
        raise AssertionError("not used")

    def peers_ready(self) -> bool:
        return True

    def contended(self) -> bool:
        return False


class _BrokenProbe(_NeverContended):
    def contended(self) -> bool:
        raise OSError("lease directory unreadable")


class _Held:
    def __init__(self) -> None:
        self.released = 0

    def release(self) -> None:
        self.released += 1


class _FakeLeases(_NeverContended):
    def __init__(self) -> None:
        self.held = _Held()
        self.acquired = 0

    def acquire(self, *, deadline: float | None = None) -> _Held:
        self.acquired += 1
        self.held = _Held()
        return self.held


def test_an_unreadable_probe_is_read_as_contention() -> None:
    leases = _FakeLeases()
    leases.contended = _BrokenProbe().contended  # type: ignore[method-assign]
    events = _Events()
    manager = ResourceManager(
        allow_warm_pool=True,
        idle_grace_seconds=30,
        budgets=WarmBudgets(2, 4 * GIB, 6 * GIB, 4),
        shared_gpu=SharedGpu(leases=leases, poll_seconds=0.01),
    )
    manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
    try:
        manager.acquire("model").release()
        assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)
        assert leases.held.released == 1
    finally:
        manager.close()


def test_a_failed_start_and_close_release_the_lease() -> None:
    leases = _FakeLeases()
    budgets = WarmBudgets(2, 4 * GIB, 6 * GIB, 4)
    manager = ResourceManager(
        allow_warm_pool=True,
        idle_grace_seconds=30,
        budgets=budgets,
        shared_gpu=SharedGpu(leases=leases, poll_seconds=0.01),
    )
    manager.register(
        "bad", start=_Events(fail_start=True).start, stop=lambda: None, footprint=_footprint()
    )
    with pytest.raises(RuntimeError, match="start failed"):
        manager.acquire("bad")
    assert leases.held.released == 1
    good = _Events()
    manager.register("good", start=good.start, stop=good.stop, footprint=_footprint())
    manager.acquire("good").release()
    assert manager.snapshot()["good"] == (ResourceState.RUNNING, 0) and leases.acquired == 2
    manager.close()
    assert leases.held.released == 1 and good.log == ["start", "stop"]


def test_the_wait_for_a_held_gpu_is_bounded_by_the_lease_timeout(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = _root(project_tmp)
    _publish_peers(root, request)
    holder = _peer(root, "editor").acquire((0,))
    try:
        kwargs = residency_from_execution(
            _execution(_sharing(lease_timeout_seconds=0.3), contention_poll_seconds=0.02),
            ProjectPaths(root),
        )
        events = _Events()
        with ResourceManager(**kwargs) as manager:
            manager.register("model", start=events.start, stop=events.stop, footprint=_footprint())
            with pytest.raises(GpuLeaseTimeoutError):
                manager.acquire("model")
            assert events.log == []
            assert manager.snapshot()["model"] == (ResourceState.STOPPED, 0)
    finally:
        holder.release()


def test_closing_a_shared_pool_withdraws_its_protocol_declaration(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    """The execution declaration is withdrawn when its owning pool closes."""

    root = project_tmp
    _publish_peers(root, request)
    kwargs = residency_from_execution(_execution(_sharing()), ProjectPaths(root))
    events = _Events()
    directory = root / ".tmp" / "leases"
    with ResourceManager(**kwargs) as manager:
        manager.register("r", start=events.start, stop=events.stop, footprint=_footprint())
        assert not tuple(directory.glob("protocol-v4-execution.*"))
        manager.start()
        (marker,) = directory.glob("protocol-v4-execution.*")
        with manager.use("r"):
            pass
    assert not marker.exists()


def test_closing_an_async_shared_pool_withdraws_its_protocol_declaration(
    project_tmp: Path, request: pytest.FixtureRequest
) -> None:
    root = project_tmp
    _publish_peers(root, request)
    manager = AsyncResourceManager(
        **residency_from_execution(_execution(_sharing()), ProjectPaths(root))
    )
    events = _Events()

    async def scenario() -> None:
        directory = root / ".tmp" / "leases"
        async with manager:
            await manager.register(
                "r", start=events.start, stop=events.stop, footprint=_footprint()
            )
            assert not tuple(directory.glob("protocol-v4-execution.*"))
            async with manager.use("r"):
                pass
            (marker,) = directory.glob("protocol-v4-execution.*")
        assert not marker.exists()

    asyncio.run(scenario())
