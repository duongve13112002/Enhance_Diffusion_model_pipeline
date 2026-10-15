"""CPU tests for the R2 WP12-A1 host GPU lease (OS file locks; no GPU is touched)."""

from __future__ import annotations

import asyncio
import errno
import os
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_editor_service import _run_concurrently, make_request, tracker
from test_editor_service import service as editor_service
from test_sam3_service import FakeAdapter, config, response, work_item

import image_correction.gpu_lease as lease_module
from image_correction.concurrency import ServiceBusyError
from image_correction.gpu_lease import (
    EMBEDDING_LEASE_LABEL,
    GPU_LEASE_CONFLICT_CODE,
    GpuLease,
    GpuLeaseConflictError,
    GpuLeaseError,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    LeasedBackendFactory,
    SlotGpuLeases,
    cuda_index_of,
    earliest_deadline,
    gpu_lease_manager_from_settings,
    leased_embedding_backend_factory,
    slot_gpu_leases_from_settings,
)
from image_correction.paths import ProjectPaths
from image_correction.sam3_contracts import SamResponse, SamWorkItem
from image_correction.sam3_service import Sam3ManagedService
from tests.config_factories import host_lease_sharing

ROOT = Path(__file__).resolve().parents[2]


def host_lease(directory: Path, timeout: float = 5.0) -> GpuLeaseManager:
    return GpuLeaseManager(GpuLeasePolicy("host_lease", directory, timeout))


def dedicated(directory: Path) -> GpuLeaseManager:
    return GpuLeaseManager(GpuLeasePolicy("dedicated", directory, None))


def test_lease_is_exclusive_across_managers_and_released_idempotently(project_tmp: Path) -> None:
    first = host_lease(project_tmp)
    second = host_lease(project_tmp, timeout=0.2)
    lease = first.acquire((0,))
    assert first.snapshot()["held_gpu_ids"] == [0]
    with pytest.raises(GpuLeaseTimeoutError) as raised:
        second.acquire((0,))
    # A lease timeout is backpressure: services map it to 429/503 like admission.
    assert isinstance(raised.value, ServiceBusyError)
    assert second.snapshot()["timeouts_total"] == 1
    lease.release()
    lease.release()
    assert lease.released and first.snapshot()["held_gpu_ids"] == []
    with second.acquire((0,)) as again:
        assert again.gpu_ids == (0,)
    assert not (set(os.listdir(project_tmp)) - {"gpu-0.lock"})


def test_dedicated_mode_never_waits_and_reports_a_conflict(project_tmp: Path) -> None:
    holder = host_lease(project_tmp).acquire((3,))
    started = time.monotonic()
    manager = dedicated(project_tmp)
    with pytest.raises(GpuLeaseConflictError):
        manager.acquire((3,))
    assert time.monotonic() - started < 1.0
    assert manager.snapshot()["conflicts_total"] == 1
    holder.release()
    manager.acquire((3,)).release()


def test_acquisition_is_all_or_nothing(project_tmp: Path) -> None:
    held = host_lease(project_tmp).acquire((1,))
    with pytest.raises(GpuLeaseTimeoutError):
        host_lease(project_tmp, timeout=0.2).acquire((0, 1))
    # GPU 0 was not left locked by the partial attempt.
    host_lease(project_tmp, timeout=0.2).acquire((0,)).release()
    held.release()


def test_waiter_acquires_after_the_holder_releases(project_tmp: Path) -> None:
    holder = host_lease(project_tmp).acquire((2,))
    waiter = host_lease(project_tmp, timeout=5.0)
    result: list[float] = []

    def wait_for_lease() -> None:
        started = time.monotonic()
        waiter.acquire((2,)).release()
        result.append(time.monotonic() - started)

    thread = threading.Thread(target=wait_for_lease)
    thread.start()
    time.sleep(0.2)
    assert waiter.snapshot()["waiting"] == 1
    holder.release()
    thread.join(timeout=5)
    assert result and 0.1 < result[0] < 5.0


def test_batch_deadline_bounds_the_configured_wait(project_tmp: Path) -> None:
    holder = host_lease(project_tmp).acquire((4,))
    started = time.monotonic()
    with pytest.raises(GpuLeaseTimeoutError):
        host_lease(project_tmp, timeout=30.0).acquire((4,), deadline=time.monotonic() + 0.2)
    assert time.monotonic() - started < 2.0
    holder.release()


def test_distinct_gpus_are_leased_in_parallel_and_one_gpu_is_serialized(
    project_tmp: Path,
) -> None:
    """Non-sequential execution: independent GPUs overlap, one GPU never does."""

    lock = threading.Lock()
    active: dict[int, int] = {0: 0, 1: 0}
    peak = {"total": 0, 0: 0, 1: 0}
    barrier = threading.Barrier(4)

    def worker(gpu: int) -> None:
        manager = host_lease(project_tmp, timeout=10.0)
        barrier.wait(timeout=5)
        with manager.acquire((gpu,)):
            with lock:
                active[gpu] += 1
                peak[gpu] = max(peak[gpu], active[gpu])
                peak["total"] = max(peak["total"], active[0] + active[1])
            time.sleep(0.1)
            with lock:
                active[gpu] -= 1

    threads = [threading.Thread(target=worker, args=(gpu,)) for gpu in (0, 0, 1, 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads)
    assert peak[0] == 1 and peak[1] == 1
    assert peak["total"] == 2


def test_killed_holder_process_releases_its_lease(project_tmp: Path) -> None:
    lease_directory = project_tmp / "leases"
    script = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy\n"
        "manager = GpuLeaseManager(GpuLeasePolicy('host_lease', Path(sys.argv[1]), 5.0))\n"
        "lease = manager.acquire((7,))\n"
        "print('held', flush=True)\n"
        "time.sleep(60)\n"
    )
    environment = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "TEMP": str(project_tmp),
        "TMP": str(project_tmp),
    }
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(lease_directory)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=environment,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == b"held"
        with pytest.raises(GpuLeaseConflictError):
            dedicated(lease_directory).acquire((7,))
        child.kill()
        child.wait(timeout=10)
        # The OS drops the lock with the process; the bounded wait absorbs its latency.
        host_lease(lease_directory, timeout=10.0).acquire((7,)).release()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
        if child.stdout is not None:
            child.stdout.close()


@pytest.mark.asyncio
async def test_async_acquire_waits_without_blocking_and_is_cancellation_safe(
    project_tmp: Path,
) -> None:
    holder = host_lease(project_tmp).acquire((5,))
    manager = host_lease(project_tmp, timeout=10.0)
    waiter = asyncio.create_task(manager.acquire_async((5,)))
    await asyncio.sleep(0.15)
    assert not waiter.done() and manager.snapshot()["waiting"] == 1
    waiter.cancel()
    await asyncio.wait({waiter}, timeout=5)
    assert waiter.cancelled() and manager.snapshot()["waiting"] == 0
    holder.release()
    lease = await manager.acquire_async((5,))
    assert manager.snapshot()["held_gpu_ids"] == [5]
    lease.release()


def test_policy_and_request_validation(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="never wait"):
        GpuLeasePolicy("dedicated", project_tmp, 1.0)
    with pytest.raises(ValueError, match="timeout is invalid"):
        GpuLeasePolicy("host_lease", project_tmp, None)
    with pytest.raises(ValueError, match="mode is invalid"):
        GpuLeasePolicy("shared", project_tmp, 1.0)  # type: ignore[arg-type]
    manager = host_lease(project_tmp)
    for invalid in ((), (0, 0), (-1,), (100,), (True,)):
        with pytest.raises(ValueError):
            manager.acquire(invalid)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="poll interval"):
        GpuLeaseManager(GpuLeasePolicy("host_lease", project_tmp, 1.0), poll_seconds=0)
    assert earliest_deadline((None, 3.0, 2.0)) == 2.0 and earliest_deadline((None,)) is None
    assert cuda_index_of("CUDA3") == 3 and cuda_index_of("cuda:12") == 12
    assert cuda_index_of("cpu") is None


def test_settings_build_the_configured_manager_and_slot_mapping(project_tmp: Path) -> None:
    paths = ProjectPaths(ROOT)
    assert gpu_lease_manager_from_settings(paths, None) is None
    sharing = host_lease_sharing(lease_timeout_seconds=12.5)
    manager = gpu_lease_manager_from_settings(paths, sharing)
    assert manager is not None
    assert manager.policy.timeout_seconds == 12.5
    assert manager.policy.directory == ROOT / ".tmp" / "gpu-leases"
    slots = slot_gpu_leases_from_settings(paths, sharing, gpu_ids=(3, 5), worker_count=2)
    assert slots is not None and slots.snapshot()["slot_gpu_ids"] == {"0": [3], "1": [5]}
    with pytest.raises(ValueError, match="exceed"):
        slot_gpu_leases_from_settings(paths, sharing, gpu_ids=(3,), worker_count=2)
    with pytest.raises(ValueError, match="project paths"):
        gpu_lease_manager_from_settings(object(), sharing)
    with pytest.raises(GpuLeaseError, match="no configured GPU"):
        SlotGpuLeases(host_lease(project_tmp), {0: (0,)}).acquire(1)


def test_unexpected_lock_error_closes_every_opened_descriptor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA P3-6: an OS error from the lock call must not leak the lock-file descriptor."""

    opened: list[int] = []
    real_open = os.open

    def recording_open(*args: Any, **kwargs: Any) -> int:
        descriptor = real_open(*args, **kwargs)
        opened.append(descriptor)
        return descriptor

    calls = 0

    def failing_lock(descriptor: int) -> bool:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError(errno.EIO, "synthetic lock failure")
        return True

    monkeypatch.setattr(lease_module.os, "open", recording_open)
    monkeypatch.setattr(lease_module, "_lock_file", failing_lock)
    monkeypatch.setattr(lease_module, "_unlock_file", lambda _descriptor: None)
    manager = host_lease(project_tmp)
    with pytest.raises(OSError, match="synthetic lock failure"):
        manager.acquire((0, 1))
    assert len(opened) == 2
    for descriptor in opened:
        with pytest.raises(OSError):
            os.fstat(descriptor)
    assert manager.snapshot()["held_gpu_ids"] == []


@pytest.mark.asyncio
async def test_knowledge_runtime_maps_a_gpu_conflict_to_its_documented_503() -> None:
    """QA P3-5: the in-process knowledge embedding path keeps the conflict status."""

    from image_correction.knowledge_api import KnowledgeApiError
    from image_correction.knowledge_production import _ManagedEmbeddingRuntime
    from image_correction.managed_embeddings import ManagedEmbeddingError

    class FailingService:
        def __init__(self, code: str) -> None:
            self.code = code

        async def embed(self, *_args: object, **_kwargs: object) -> object:
            raise ManagedEmbeddingError(self.code, "private detail")

    conflicting: Any = FailingService(GPU_LEASE_CONFLICT_CODE)
    conflict = _ManagedEmbeddingRuntime(conflicting)
    with pytest.raises(KnowledgeApiError) as mapped:
        await conflict.embed(("text",), input_kind="query")
    assert (mapped.value.status_code, mapped.value.code) == (503, "gpu_lease_conflict")
    assert "private" not in mapped.value.message
    timing_out: Any = FailingService("managed_embedding_timeout")
    other = _ManagedEmbeddingRuntime(timing_out)
    with pytest.raises(ManagedEmbeddingError) as unchanged:
        await other.embed(("text",), input_kind="query")
    assert unchanged.value.code == "managed_embedding_timeout"


class _Backend:
    def __init__(self) -> None:
        self.closed = False
        self.dimensions = 8

    async def encode(self, texts: Sequence[str], *, instruction: str | None) -> list[list[float]]:
        return [[0.0] for _ in texts]

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_leased_embedding_factory_holds_the_gpu_until_the_backend_closes(
    project_tmp: Path,
) -> None:
    calls: list[str] = []

    async def inner(_settings: object, *, device_id: str) -> _Backend:
        calls.append(device_id)
        return _Backend()

    manager = host_lease(project_tmp)
    factory = LeasedBackendFactory(inner, manager)
    backend = await factory(object(), device_id="CUDA1")
    assert manager.snapshot()["held_gpu_ids"] == [1]
    assert await backend.encode(["a"], instruction=None) == [[0.0]]
    assert backend.dimensions == 8
    await backend.aclose()
    assert manager.snapshot()["held_gpu_ids"] == []
    cpu = await factory(object(), device_id="cpu")
    assert isinstance(cpu, _Backend) and manager.snapshot()["acquired_total"] == 1
    assert calls == ["CUDA1", "cpu"]


@pytest.mark.asyncio
async def test_leased_embedding_factory_releases_when_loading_fails(project_tmp: Path) -> None:
    async def failing(_settings: object, *, device_id: str) -> _Backend:
        raise RuntimeError("synthetic load failure")

    manager = host_lease(project_tmp)
    with pytest.raises(RuntimeError, match="synthetic load failure"):
        await LeasedBackendFactory(failing, manager)(object(), device_id="cuda:2")
    assert manager.snapshot()["held_gpu_ids"] == []


def test_embedding_factory_wrapper_follows_the_configured_sharing(project_tmp: Path) -> None:
    sentinel = object()
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(project_tmp),
        settings=SimpleNamespace(
            knowledge=SimpleNamespace(embedding=SimpleNamespace(gpu_sharing=None))
        ),
    )
    assert leased_embedding_backend_factory(resolved, sentinel) is sentinel
    resolved.settings.knowledge.embedding.gpu_sharing = host_lease_sharing()
    wrapped = leased_embedding_backend_factory(resolved, sentinel)
    assert isinstance(wrapped, LeasedBackendFactory)
    assert wrapped.manager.policy.timeout_seconds == 60.0
    # R3 POLICY (320): the embedding service names itself and publishes gpu-lease/2, so a
    # warm SAM beside it (peer label "embedding") may share the GPU through the host lease.
    assert wrapped.manager.policy.label == EMBEDDING_LEASE_LABEL == "embedding"
    peer = host_lease(project_tmp / ".tmp" / "gpu-leases")
    assert peer.missing_protocol(["embedding", "vlm"]) == ("vlm",)


def test_sam_service_holds_the_slot_lease_only_while_the_model_is_resident(
    project_tmp: Path,
) -> None:
    observed: list[list[int]] = []
    manager = host_lease(project_tmp)

    class ObservingAdapter(FakeAdapter):
        def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
            observed.append(manager.snapshot()["held_gpu_ids"])
            return tuple(response(item) for item in items)

    service = Sam3ManagedService(config(), lambda _slot: ObservingAdapter())
    service.attach_gpu_leases(SlotGpuLeases(manager, {0: (6,)}))
    with pytest.raises(RuntimeError, match="already attached"):
        service.attach_gpu_leases(SlotGpuLeases(manager, {0: (6,)}))
    try:
        service.segment(work_item(1))
        assert observed == [[6]]
        assert manager.snapshot()["held_gpu_ids"] == []
        snapshot = service.gpu_lease_snapshot()
        assert snapshot is not None and snapshot["acquired_total"] == 1
    finally:
        service.close()


def test_sam_service_maps_a_lease_timeout_to_busy_and_returns_the_slot(
    project_tmp: Path,
) -> None:
    holder = host_lease(project_tmp).acquire((6,))
    created: list[int] = []
    service = Sam3ManagedService(
        config(),
        lambda slot: created.append(slot) or FakeAdapter(),  # type: ignore[func-returns-value]
    )
    service.attach_gpu_leases(SlotGpuLeases(host_lease(project_tmp, timeout=0.2), {0: (6,)}))
    try:
        with pytest.raises(ServiceBusyError):
            service.segment(work_item(1))
        assert created == []
        holder.release()
        assert service.segment(work_item(2)).request_id == "request-2"
    finally:
        service.close()


def test_sam_service_keeps_the_lease_when_unload_fails(project_tmp: Path) -> None:
    manager = host_lease(project_tmp)

    class StuckAdapter(FakeAdapter):
        def unload(self) -> None:
            raise RuntimeError("synthetic unload failure")

    taken: list[GpuLease] = []

    class RecordingLeases(SlotGpuLeases):
        def acquire(self, slot: int, *, deadline: float | None = None) -> GpuLease:
            lease = super().acquire(slot, deadline=deadline)
            taken.append(lease)
            return lease

    service = Sam3ManagedService(config(), lambda _slot: StuckAdapter())
    service.attach_gpu_leases(RecordingLeases(manager, {0: (6,)}))
    try:
        with pytest.raises(RuntimeError, match="synthetic unload failure"):
            service.segment(work_item(1))
        # Fail closed: the GPU may still hold the model, so the lease stays held.
        assert manager.snapshot()["held_gpu_ids"] == [6]
        with pytest.raises(RuntimeError):
            service.close()
        assert manager.snapshot()["held_gpu_ids"] == [6]
    finally:
        # The product keeps the lock open on purpose; the test must close its descriptor
        # so Windows can remove the scratch directory.
        for lease in taken:
            lease.release()


def test_sam_service_uses_one_lease_per_worker_slot_in_parallel(project_tmp: Path) -> None:
    manager = host_lease(project_tmp, timeout=5.0)
    lock = threading.Lock()
    held: list[list[int]] = []

    class SlowAdapter(FakeAdapter):
        def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
            time.sleep(0.1)
            with lock:
                held.append(manager.snapshot()["held_gpu_ids"])
            return tuple(response(item) for item in items)

    multi = replace(config(), max_batch_size=1, max_concurrent_requests=4, worker_count=2)
    service = Sam3ManagedService(multi, lambda _slot: SlowAdapter())
    service.attach_gpu_leases(SlotGpuLeases(manager, {0: (0,), 1: (1,)}))
    barrier = threading.Barrier(3)
    errors: list[BaseException] = []

    def caller(index: int) -> None:
        try:
            barrier.wait(timeout=5)
            service.segment(work_item(index))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=caller, args=(index,)) for index in (1, 2)]
    try:
        for thread in threads:
            thread.start()
        barrier.wait(timeout=5)
        for thread in threads:
            thread.join(timeout=10)
        assert not errors
        assert [0, 1] in held
        assert manager.snapshot()["held_gpu_ids"] == []
    finally:
        service.close()


def test_editor_workers_lease_their_own_gpus_and_overlap(project_tmp: Path) -> None:
    state = tracker()
    managed = editor_service(2, state, batch_size=1)
    manager = host_lease(project_tmp, timeout=1.0)
    managed.attach_gpu_leases(SlotGpuLeases(manager, {0: (0,), 1: (1,)}))
    try:
        results, errors = _run_concurrently(
            managed, ("request-slow", "request-1", "request-2", "request-3")
        )
        assert not errors and len(results) == 4
        assert int(state["max_active"]) >= 2
        assert manager.snapshot()["held_gpu_ids"] == []
        info = managed.gpu_lease_snapshot()
        assert info is not None and info["acquired_total"] == 4
        assert info["slot_gpu_ids"] == {"0": [0], "1": [1]}
    finally:
        managed.close()


def test_editor_lease_timeout_is_busy_and_returns_the_worker_slot(project_tmp: Path) -> None:
    holder = host_lease(project_tmp).acquire((0,))
    state = tracker()
    managed = editor_service(1, state)
    managed.attach_gpu_leases(SlotGpuLeases(host_lease(project_tmp, timeout=0.2), {0: (0,)}))
    try:
        with pytest.raises(ServiceBusyError):
            managed.edit(make_request("request-1", active_capabilities=managed.capabilities))
        assert state["batches"] == []
        holder.release()
        result = managed.edit(make_request("request-2", active_capabilities=managed.capabilities))
        assert result.request_id == "request-2"
    finally:
        managed.close()


def test_editor_keeps_the_lease_when_unload_fails(project_tmp: Path) -> None:
    state = tracker()
    managed = editor_service(1, state)
    manager = host_lease(project_tmp)
    managed.attach_gpu_leases(SlotGpuLeases(manager, {0: (0,)}))
    registry: Any = managed._registries[0]
    original = registry.unload
    registry.unload = lambda: (_ for _ in ()).throw(RuntimeError("synthetic unload failure"))
    with pytest.raises(RuntimeError, match="synthetic unload failure"):
        managed.edit(make_request("request-1", active_capabilities=managed.capabilities))
    assert manager.snapshot()["held_gpu_ids"] == [0]
    # A later successful unload during close releases it.
    registry.unload = original
    managed.close()
    assert manager.snapshot()["held_gpu_ids"] == []


def inheritable_as_linux(lease: Any) -> tuple[int, ...]:
    """Ask for the descriptors as Linux would; flock sharing is not a Windows concept."""

    real = lease_module.sys
    lease_module.sys = SimpleNamespace(platform="linux")
    try:
        return lease.inheritable_descriptors()
    finally:
        lease_module.sys = real


def test_inherited_descriptors_keep_the_native_lock_after_the_service_releases_it(
    project_tmp: Path,
) -> None:
    # A duplicated descriptor stands in for the guardian's inherited copy; the lock is
    # a real OS file lock. Only the guardian's liveness is a test double.
    lease = dedicated(project_tmp).acquire((0,))
    stand_ins = [os.dup(value) for value in inheritable_as_linux(lease)]
    assert len(stand_ins) == 1
    try:
        lease.release()  # The service exits or restarts: its own copies close.
        assert lease.released
        with pytest.raises(GpuLeaseConflictError):
            dedicated(project_tmp).acquire((0,))
        bounded = host_lease(project_tmp, timeout=0.2)
        started = time.monotonic()
        with pytest.raises(GpuLeaseTimeoutError):  # A precise, bounded refusal, never a hang.
            bounded.acquire((0,))
        assert time.monotonic() - started < 5.0
        assert bounded.snapshot()["timeouts_total"] == 1
    finally:
        for value in stand_ins:
            os.close(value)
    # The inheritor ended after reaping: only now can a replacement lease the GPU.
    dedicated(project_tmp).acquire((0,)).release()


def test_unshared_release_still_drops_the_lock_even_with_a_stray_duplicate(
    project_tmp: Path,
) -> None:
    lease = dedicated(project_tmp).acquire((0,))
    stray = os.dup(lease._handles[0])
    try:
        lease.release()  # Never shared with a guardian: explicit unlock, as before.
        dedicated(project_tmp).acquire((0,)).release()
    finally:
        os.close(stray)


def test_windows_leases_share_nothing_and_release_normally(project_tmp: Path) -> None:
    lease = dedicated(project_tmp).acquire((0,))
    real = lease_module.sys
    lease_module.sys = SimpleNamespace(platform="win32")
    try:
        assert lease.inheritable_descriptors() == ()
    finally:
        lease_module.sys = real
    assert lease._shared_with_child is False
    lease.release()
    dedicated(project_tmp).acquire((0,)).release()


def test_released_lease_cannot_share_descriptors(project_tmp: Path) -> None:
    lease = dedicated(project_tmp).acquire((0,))
    lease.release()
    with pytest.raises(GpuLeaseError, match="already released"):
        lease.inheritable_descriptors()


def test_editor_service_binds_the_lease_to_its_adapter_only_while_held(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tracker()
    managed = editor_service(1, state)
    manager = host_lease(project_tmp)
    managed.attach_gpu_leases(SlotGpuLeases(manager, {0: (0,)}))
    backend: Any = managed._registries[0].resolve(managed.capabilities.backend_id)
    bindings: list[tuple[int, ...]] = []
    held_during: list[list[int]] = []
    backend.bind_gpu_lease_descriptors = lambda descriptors: bindings.append(tuple(descriptors))
    original_edit = backend.edit_batch

    def observing_edit(items: Any) -> Any:
        held_during.append(manager.snapshot()["held_gpu_ids"])
        return original_edit(items)

    backend.edit_batch = observing_edit
    original = lease_module.GpuLease.inheritable_descriptors

    def as_linux(self: Any) -> tuple[int, ...]:
        real = lease_module.sys
        lease_module.sys = SimpleNamespace(platform="linux")
        try:
            return original(self)
        finally:
            lease_module.sys = real

    monkeypatch.setattr(lease_module.GpuLease, "inheritable_descriptors", as_linux)
    try:
        managed.edit(make_request("request-1", active_capabilities=managed.capabilities))
        assert held_during == [[0]]
        assert len(bindings) == 2 and len(bindings[0]) == 1 and bindings[1] == ()
        assert manager.snapshot()["held_gpu_ids"] == []
    finally:
        managed.close()


def test_editor_service_releases_the_lease_when_binding_fails(project_tmp: Path) -> None:
    state = tracker()
    managed = editor_service(1, state)
    manager = host_lease(project_tmp)
    managed.attach_gpu_leases(SlotGpuLeases(manager, {0: (0,)}))
    backend: Any = managed._registries[0].resolve(managed.capabilities.backend_id)

    def refuse(_descriptors: Any) -> None:
        raise RuntimeError("synthetic bind failure")

    backend.bind_gpu_lease_descriptors = refuse
    try:
        with pytest.raises(RuntimeError, match="synthetic bind failure"):
            managed.edit(make_request("request-1", active_capabilities=managed.capabilities))
        assert manager.snapshot()["held_gpu_ids"] == []
        assert state["batches"] == []  # The batch never ran without its exclusion bound.
        with host_lease(project_tmp).acquire((0,)):  # Lock really dropped; slot is free.
            pass
    finally:
        managed.close()


# Attempt 5 (Opus P3-2): a Linux lease directory must be on a local filesystem.
MOUNTINFO = "\n".join(
    [
        "22 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw",
        "40 22 0:50 / /srv/project rw - nfs4 server:/export rw",
        "41 40 8:2 / /srv/project/.tmp rw - ext4 /dev/sdb1 rw",
        r"42 22 0:51 / /mnt/with\040space rw - cifs //host/share rw",
        "43 22 0:52 / /srv/cluster rw - fuse.sshfs host:/data rw",
    ]
)


def test_mount_lookup_uses_the_longest_containing_mount_point() -> None:
    from image_correction.gpu_lease import mount_filesystem_type

    assert mount_filesystem_type("/srv/project/.tmp/gpu-leases", MOUNTINFO) == "ext4"
    assert mount_filesystem_type("/srv/project/models", MOUNTINFO) == "nfs4"
    assert mount_filesystem_type("/srv/project", MOUNTINFO) == "nfs4"
    assert mount_filesystem_type("/srv/projectx/leases", MOUNTINFO) == "ext4"  # Per component.
    assert mount_filesystem_type("/mnt/with space/leases", MOUNTINFO) == "cifs"
    overmount = MOUNTINFO + "\n44 22 0:53 / /srv/project rw - ext4 /dev/sdc1 rw"
    assert mount_filesystem_type("/srv/project/models", overmount) == "ext4"
    for malformed in ("garbage", "1 2 3 - ext4 x", "22 1 8:1 / / rw - ", ""):
        with pytest.raises(ValueError):
            mount_filesystem_type("/srv/project", malformed)
    with pytest.raises(ValueError, match="absolute"):
        mount_filesystem_type("relative/leases", MOUNTINFO)


@pytest.mark.parametrize(
    "directory,refused",
    [
        ("/srv/project/.tmp/gpu-leases", None),
        ("/srv/project/gpu-leases", "nfs4"),
        ("/mnt/with space/gpu-leases", "cifs"),
        ("/srv/cluster/gpu-leases", "fuse.sshfs"),
    ],
)
def test_lease_directory_on_a_network_filesystem_is_refused(
    monkeypatch: pytest.MonkeyPatch, directory: str, refused: str | None
) -> None:
    from pathlib import PurePosixPath

    from image_correction.gpu_lease import require_local_lease_directory

    monkeypatch.setattr(lease_module, "_read_mountinfo", lambda: MOUNTINFO)
    if refused is None:
        require_local_lease_directory(PurePosixPath(directory))  # type: ignore[arg-type]
        return
    with pytest.raises(ValueError, match=f"local filesystem, not {refused}"):
        require_local_lease_directory(PurePosixPath(directory))  # type: ignore[arg-type]


@pytest.mark.parametrize("failure", [OSError("test-owned procfs denied"), "malformed"])
def test_unverifiable_lease_directory_locality_fails_closed(
    monkeypatch: pytest.MonkeyPatch, failure: object
) -> None:
    from pathlib import PurePosixPath

    from image_correction.gpu_lease import require_local_lease_directory

    def read() -> str:
        if isinstance(failure, BaseException):
            raise failure
        return "garbage"

    monkeypatch.setattr(lease_module, "_read_mountinfo", read)
    directory = PurePosixPath("/srv/project/.tmp/gpu-leases")
    with pytest.raises(ValueError, match="cannot be verified as local"):
        require_local_lease_directory(directory)  # type: ignore[arg-type]


@pytest.mark.parametrize("platform,checked", [("linux", True), ("win32", False)])
def test_settings_check_lease_directory_locality_only_on_linux(
    monkeypatch: pytest.MonkeyPatch, platform: str, checked: bool
) -> None:
    calls: list[Path] = []

    def refuse(directory: Path) -> None:
        calls.append(directory)
        raise ValueError("test-owned network filesystem")

    monkeypatch.setattr(lease_module, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(lease_module, "require_local_lease_directory", refuse)
    sharing = host_lease_sharing(lease_timeout_seconds=12.5)
    if checked:
        with pytest.raises(ValueError, match="network filesystem"):
            gpu_lease_manager_from_settings(ProjectPaths(ROOT), sharing)
        assert calls == [ROOT / ".tmp" / "gpu-leases"]
    else:
        assert gpu_lease_manager_from_settings(ProjectPaths(ROOT), sharing) is not None
        assert calls == []


@pytest.mark.skipif(sys.platform != "linux", reason="Linux CPU CI mount table; locally not_run")
def test_linux_project_lease_directory_is_on_a_local_filesystem(project_tmp: Path) -> None:
    from image_correction.gpu_lease import require_local_lease_directory

    require_local_lease_directory(project_tmp / "leases")
