"""OCR supervisor lifecycle with a labelled fake worker running the real frame loop.

The double (``tests/support/fake_ocr_worker.py``) is a real subprocess speaking the real
``ocr-worker-1`` protocol; it proves ordering, kill, restart and release behaviour, never
reader quality. Real readers are covered by the bounded CPU smoke recorded in the task file.
"""

from __future__ import annotations

import asyncio
import io
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from PIL import Image

from image_correction import ocr_supervisor as sup
from image_correction.gpu_lease import GpuLeaseError, GpuLeaseTimeoutError
from image_correction.gpu_ledger import BudgetedClaim, GpuCapacity
from image_correction.ocr_artifacts import VerifiedWeights
from image_correction.ocr_contracts import OcrError
from image_correction.ocr_environment import child_environment
from image_correction.ocr_image import PreparedImage
from image_correction.ocr_service import OcrService
from image_correction.ocr_settings import OcrSettings
from image_correction.paths import ProjectPaths
from image_correction.sam3_process_ownership import WindowsJob
from tests.support.bounded_io import bounded_readline
from tests.support.fake_ocr_backend import code_of, settings_for, uri

ROOT = Path(__file__).resolve().parents[2]
FAKE = ROOT / "tests" / "support" / "fake_ocr_worker.py"


def profile(name: str = "ocr", **overrides: Any) -> OcrSettings:
    raw = yaml.safe_load((ROOT / f"configs/services/{name}.example.yaml").read_text("utf-8"))["ocr"]
    raw.update(overrides)
    return OcrSettings.model_validate(raw)


def cpu_profile(workers: int = 1, **overrides: Any) -> OcrSettings:
    base = profile()
    resources = base.resources.model_copy(update={"workers_per_gpu": workers})
    return profile(resources=resources.model_dump(mode="python"), **overrides)


def prepared(side: int = 8) -> PreparedImage:
    buffer = io.BytesIO()
    Image.new("RGB", (side, side), (10, 20, 30)).save(buffer, format="PNG")
    return PreparedImage(
        original=(side, side),
        reader_input=(side, side),
        frame=cast(Any, None),
        png=buffer.getvalue(),
        sha256="0" * 64,
    )


def verified(_: Path, __: Any) -> VerifiedWeights:
    return VerifiedWeights(root=Path("."), components=())


@pytest.fixture
def mode(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Select the fake worker's behaviour for children started afterwards.

    A list gives one behaviour per slot, in slot order (the last one repeats).
    """
    chosen: dict[str, Any] = {"value": "ok", "calls": 0}
    original = sup.worker_init_config

    def patched(settings: OcrSettings, components: Any, gpu_id: int | None) -> dict[str, Any]:
        config = original(settings, components, gpu_id)
        value = chosen["value"]
        if isinstance(value, list):
            value = value[min(chosen["calls"], len(value) - 1)]
            chosen["calls"] += 1
        config["settings"] = {**config["settings"], "mode": value}
        return config

    monkeypatch.setattr(sup, "worker_init_config", patched)
    monkeypatch.setattr(sup, "child_environment", _environment(child_environment))

    def select(value: str | list[str]) -> None:
        chosen["value"], chosen["calls"] = value, 0

    return select


def _environment(real: Any) -> Any:
    def build(**kwargs: Any) -> dict[str, str]:
        environment = real(**{**kwargs, "cuda": False})
        environment["PYTHONPATH"] = str(ROOT / "src")
        return cast(dict[str, str], environment)

    return build


def make(tmp_path: Path, settings: OcrSettings | None = None, **kwargs: Any) -> sup.OcrSupervisor:
    return sup.OcrSupervisor(
        settings or cpu_profile(),
        ProjectPaths(tmp_path),
        lease_manager=kwargs.pop("lease_manager", None),
        base_environment=kwargs.pop("base_environment", {}),
        weights_verifier=verified,
        interpreter=Path(sys.executable),
        script=FAKE,
        **kwargs,
    )


async def run_one(supervisor: sup.OcrSupervisor, timeout: float = 30.0) -> list[Any]:
    return await supervisor.run([prepared()], timeout=timeout, wait_seconds=30.0)


def test_runs_a_batch_and_stops_with_every_child_reaped(tmp_path: Path, mode: Any) -> None:
    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        assert supervisor.snapshot()["slots_ready"] == 1
        result = await run_one(supervisor)
        assert result[0]["size"] == [8, 8]
        evidence = await supervisor.stop()
        assert [release.exited for release in evidence.releases] == [True]
        assert not sup.process_alive(result[0]["pid"])
        assert supervisor.snapshot()["state"] == "idle"

    asyncio.run(scenario())


def test_two_workers_serve_two_batches_at_once(tmp_path: Path, mode: Any) -> None:
    async def scenario() -> None:
        supervisor = make(tmp_path, cpu_profile(workers=2))
        await supervisor.start()
        first, second = await asyncio.gather(run_one(supervisor), run_one(supervisor))
        assert first[0]["pid"] != second[0]["pid"]
        await supervisor.stop()

    asyncio.run(scenario())


def test_reported_failure_keeps_the_worker(tmp_path: Path, mode: Any) -> None:
    mode("flaky")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        with pytest.raises(OcrError) as caught:
            await run_one(supervisor)
        assert caught.value.code == "reader_failed"
        snapshot = supervisor.snapshot()
        assert (snapshot["slots_ready"], snapshot["worker_restarts"]) == (1, 0)
        assert (await run_one(supervisor))[0]["size"] == [8, 8]
        await supervisor.stop()

    asyncio.run(scenario())


def test_crash_kills_and_restarts_the_slot(tmp_path: Path, mode: Any) -> None:
    mode("crash")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        with pytest.raises(OcrError) as caught:
            await run_one(supervisor)
        assert caught.value.code == "worker_protocol_error"
        snapshot = supervisor.snapshot()
        assert (snapshot["slots_ready"], snapshot["worker_restarts"]) == (1, 1)
        await supervisor.stop()

    asyncio.run(scenario())


def test_deadline_kills_a_hung_worker(tmp_path: Path, mode: Any) -> None:
    mode("hang")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        pid = supervisor._children[0].worker_pid
        assert pid is not None
        with pytest.raises(OcrError) as caught:
            await run_one(supervisor, timeout=1.0)
        assert caught.value.code == "request_timeout"
        assert not sup.process_alive(pid)
        await supervisor.stop()

    asyncio.run(scenario())


def test_refused_start_leaves_nothing_behind(tmp_path: Path, mode: Any) -> None:
    mode("refuse_start")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        with pytest.raises(OcrError) as caught:
            await supervisor.start()
        assert caught.value.code == "setup_refused"
        snapshot = supervisor.snapshot()
        assert (snapshot["state"], snapshot["slots_ready"]) == ("idle", 0)

    asyncio.run(scenario())


def test_stop_kills_a_worker_inside_a_batch(tmp_path: Path, mode: Any) -> None:
    mode("hang")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        pid = supervisor._children[0].worker_pid
        assert pid is not None
        pending = asyncio.ensure_future(run_one(supervisor, timeout=60.0))
        while not supervisor.snapshot()["slots_busy"]:
            await asyncio.sleep(0.05)
        evidence = await supervisor.stop()
        assert evidence.releases[0].exited
        with pytest.raises(OcrError):
            await pending
        assert not sup.process_alive(pid)

    asyncio.run(scenario())


def test_cancelled_request_kills_its_worker(tmp_path: Path, mode: Any) -> None:
    mode("hang")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        pid = supervisor._children[0].worker_pid
        assert pid is not None
        pending = asyncio.ensure_future(run_one(supervisor, timeout=60.0))
        while not supervisor.snapshot()["slots_busy"]:
            await asyncio.sleep(0.05)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert not sup.process_alive(pid)
        await supervisor.stop()

    asyncio.run(scenario())


def test_run_before_start_is_refused(tmp_path: Path, mode: Any) -> None:
    async def scenario() -> None:
        with pytest.raises(OcrError) as caught:
            await run_one(make(tmp_path))
        assert caught.value.code == "service_closed"

    asyncio.run(scenario())


class RecordingLease:
    def __init__(self, events: list[str], pids: list[int | None]) -> None:
        self._events, self._pids = events, pids

    def inheritable_descriptors(self) -> tuple[int, ...]:
        return ()

    def release(self) -> None:
        # The lease may only be released once every worker process is gone.
        assert not any(pid is not None and sup.process_alive(pid) for pid in self._pids)
        self._events.append("release")


class RecordingManager:
    def __init__(self, supervisor_pids: list[int | None]) -> None:
        self.events: list[str] = []
        self.pids = supervisor_pids
        self.gpu_ids: Any = None
        self.fail: BaseException | None = None
        # A time_shared double: no ledger claim, so no host total to compare (B2).
        self.policy = SimpleNamespace(budget=None)

    async def acquire_async(self, gpu_ids: Any, *, deadline: float | None = None) -> Any:
        if self.fail is not None:
            raise self.fail
        self.gpu_ids = tuple(gpu_ids)
        self.events.append("acquire")
        return RecordingLease(self.events, self.pids)


def gpu_supervisor(tmp_path: Path, manager: RecordingManager) -> sup.OcrSupervisor:
    settings = profile("ocr-surya-dev-8gb")
    return make(tmp_path, settings, lease_manager=manager)


@pytest.fixture
def cuda_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """The double has no GPU: skip only the managed-CUDA environment check."""
    monkeypatch.setattr(sup, "child_environment", _environment(lambda **kw: _cpu_env(kw)))


def _cpu_env(kwargs: dict[str, Any]) -> dict[str, str]:
    return child_environment(**{**kwargs, "cuda": False})


def test_lease_is_taken_before_start_and_released_after_reap(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    async def scenario() -> None:
        pids: list[int | None] = []
        manager = RecordingManager(pids)
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        pids.extend(child.worker_pid for child in supervisor._children.values())
        assert manager.events == ["acquire"]
        assert manager.gpu_ids == tuple(supervisor._settings.resources.gpu_ids)
        await supervisor.stop()
        assert manager.events == ["acquire", "release"]
        assert not supervisor.snapshot()["lease_held"]

    asyncio.run(scenario())


def test_failed_start_releases_the_lease(tmp_path: Path, mode: Any, cuda_free: None) -> None:
    mode("refuse_start")

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        with pytest.raises(OcrError) as caught:
            await supervisor.start()
        # The refusal itself surfaces (measured on the 8 GB laptop: a resource_unavailable start
        # was reported as cleanup_failed and stranded the service); the exit proves the release.
        assert caught.value.code == "setup_refused"
        assert manager.events == ["acquire", "release"]
        assert supervisor.snapshot()["state"] == "idle"

    asyncio.run(scenario())


def _device_facts(monkeypatch: pytest.MonkeyPatch, **facts: int) -> None:
    """Script the CUDA double's reported device facts (``fake_total_bytes`` and so on)."""
    original = sup.worker_init_config

    def patched(settings: OcrSettings, components: Any, gpu_id: int | None) -> dict[str, Any]:
        config = original(settings, components, gpu_id)
        config["settings"] = {**config["settings"], **facts}
        return config

    monkeypatch.setattr(sup, "worker_init_config", patched)


@pytest.mark.parametrize(
    "facts, host_total, started",
    [
        ({}, 1 << 40, True),  # the host profile names exactly the device's total
        ({}, (1 << 40) + 1, False),  # a host total above the device's: ledger fiction (B2)
        ({"fake_free_bytes": 6 * (1 << 30) - 1}, None, False),  # F-S4: the front re-decides
        ({"fake_total_bytes": 6 * (1 << 30) - 1}, None, False),  # cap + reserve above total
        ({"fake_free_bytes": 6 * (1 << 30)}, None, True),  # equality admits
    ],
)
def test_the_front_re_decides_each_cuda_worker_with_the_shared_rule(
    tmp_path: Path,
    mode: Any,
    cuda_free: None,
    monkeypatch: pytest.MonkeyPatch,
    facts: dict[str, int],
    host_total: int | None,
    started: bool,
) -> None:
    _device_facts(monkeypatch, **facts)

    async def scenario() -> None:
        pids: list[int | None] = []
        manager = RecordingManager(pids)
        if host_total is not None:
            capacity = GpuCapacity(host_total, host_total)
            manager.policy = SimpleNamespace(
                budget=BudgetedClaim({0: 6 * (1 << 30)}, {0: capacity})
            )
        supervisor = gpu_supervisor(tmp_path, manager)
        if started:
            await supervisor.start()
            pids.extend(child.worker_pid for child in supervisor._children.values())
            await supervisor.stop()
        else:
            with pytest.raises(OcrError) as caught:
                await supervisor.start()
            assert caught.value.code == "resource_unavailable"
        # Either way every worker was reaped before the lease was returned.
        assert manager.events == ["acquire", "release"]
        assert supervisor.snapshot()["state"] == "idle"

    asyncio.run(scenario())


def test_lease_timeout_is_service_busy_and_starts_nothing(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    async def scenario() -> None:
        manager = RecordingManager([])
        manager.fail = GpuLeaseTimeoutError("busy")
        supervisor = gpu_supervisor(tmp_path, manager)
        with pytest.raises(OcrError) as caught:
            await supervisor.start()
        assert caught.value.code == "service_busy"
        assert supervisor.snapshot()["slots_ready"] == 0

    asyncio.run(scenario())


def test_unreaped_worker_strands_the_lease(
    tmp_path: Path, mode: Any, cuda_free: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        child = supervisor._children[0]
        real_reap = child.reap
        monkeypatch.setattr(child, "reap", lambda: False)
        with pytest.raises(OcrError) as caught:
            await supervisor.stop()
        assert caught.value.code == "cleanup_failed"
        assert manager.events == ["acquire"]
        assert supervisor.snapshot()["state"] == "stranded"
        with pytest.raises(OcrError):
            await supervisor.start()
        monkeypatch.undo()
        real_reap()

    asyncio.run(scenario())


def test_nonzero_allocator_at_release_is_cleanup_failed_but_frees_the_lease(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("leak")

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        with pytest.raises(OcrError) as caught:
            await supervisor.stop()
        assert caught.value.code == "cleanup_failed"
        # Every child exited, so the lease is not stranded; only the allocator proof failed.
        assert manager.events == ["acquire", "release"]

    asyncio.run(scenario())


def test_gpu_workers_require_the_lease_manager_and_cpu_workers_refuse_one(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError):
        sup.OcrSupervisor(
            profile("ocr-surya-dev-8gb"),
            ProjectPaths(tmp_path),
            lease_manager=None,
            base_environment={},
        )
    with pytest.raises(ValueError):
        sup.OcrSupervisor(
            profile(),
            ProjectPaths(tmp_path),
            lease_manager=cast(Any, RecordingManager([])),
            base_environment={},
        )


def refuse_successors(supervisor: sup.OcrSupervisor) -> None:
    """Workers started from now on (a slot's successor) refuse their start."""
    for child in supervisor._children.values():
        child.spec.config["settings"]["mode"] = "refuse_start"


def test_every_slot_retired_fails_the_instance_by_name_and_returns_the_lease(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("crash")

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        refuse_successors(supervisor)
        # The second request waits for the only slot; it must be refused, not time out.
        outcomes = await asyncio.wait_for(
            asyncio.gather(run_one(supervisor), run_one(supervisor), return_exceptions=True), 20.0
        )
        codes = sorted(cast(OcrError, outcome).code for outcome in outcomes)
        assert codes == ["reader_failed", "worker_protocol_error"]
        snapshot = supervisor.snapshot()
        assert (snapshot["state"], snapshot["failure"]) == ("failed", "reader_failed")
        assert not supervisor.started and not snapshot["lease_held"]
        assert manager.events == ["acquire", "release"]
        for call in (run_one(supervisor), supervisor.start()):
            with pytest.raises(OcrError) as caught:
                await asyncio.wait_for(call, 5.0)
            assert caught.value.code == "reader_failed"
        await supervisor.stop()

    asyncio.run(scenario())


def test_a_lease_that_will_not_release_when_every_slot_is_retired_is_cleanup_failed(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("crash")

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        refuse_successors(supervisor)
        lease = supervisor._lease
        assert lease is not None

        def refuse() -> None:
            raise GpuLeaseError("scripted")

        lease.release = refuse  # type: ignore[method-assign]
        with pytest.raises(OcrError):
            await run_one(supervisor)
        assert supervisor.snapshot()["failure"] == "cleanup_failed"

    asyncio.run(scenario())


def test_a_cuda_worker_killed_inside_a_batch_at_stop_is_not_a_failed_cleanup(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("hang")

    async def scenario() -> None:
        pids: list[int | None] = []
        manager = RecordingManager(pids)
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        pids.extend(child.worker_pid for child in supervisor._children.values())
        pending = asyncio.ensure_future(run_one(supervisor, timeout=60.0))
        while not supervisor.snapshot()["slots_busy"]:
            await asyncio.sleep(0.05)
        evidence = await supervisor.stop()  # no cleanup_failed: process exit is the proof
        release = evidence.releases[0]
        assert release.exited and not release.reported
        assert manager.events == ["acquire", "release"]
        with pytest.raises(OcrError):
            await pending
        assert not any(sup.process_alive(pid) for pid in pids if pid is not None)

    asyncio.run(scenario())


def test_a_worker_that_answered_shutdown_with_a_nonzero_figure_still_fails_the_check(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("leak")

    async def scenario() -> None:
        supervisor = gpu_supervisor(tmp_path, RecordingManager([]))
        await supervisor.start()
        child = supervisor._children[0]
        real = child.close

        def reported(timeout: float) -> sup.Release:
            release = real(timeout)
            assert release.reported and release.allocator_bytes == 4096
            return release

        child.close = reported  # type: ignore[method-assign]
        with pytest.raises(OcrError) as caught:
            await supervisor.stop()
        assert caught.value.code == "cleanup_failed"

    asyncio.run(scenario())


async def children_loading(
    supervisor: sup.OcrSupervisor, count: int = 1, settle: float = 1.0
) -> list[sup.WorkerChild]:
    """The children a start in progress registered, once their handshake threads are waiting."""
    async with asyncio.timeout(30.0):
        while len(supervisor._children) < count:
            await asyncio.sleep(0.02)
    children = list(supervisor._children.values())
    await asyncio.sleep(settle)
    return children


def unblock_and_reap(children: list[sup.WorkerChild]) -> None:
    """A reader stuck on a frame queue must not outlive a failed assertion."""
    for child in children:
        for _ in range(3):
            child._frames.put(("eof", None))
        child.kill()


def gpu_workers(count: int) -> OcrSettings:
    base = profile("ocr-surya-dev-8gb")
    resources = base.resources.model_copy(update={"workers_per_gpu": count})
    return profile("ocr-surya-dev-8gb", resources=resources.model_dump(mode="python"))


def test_cancelling_a_start_in_a_slow_load_ends_every_reader_and_returns_the_lease(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("slow_init")

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        starting = asyncio.ensure_future(supervisor.start())
        children = await children_loading(supervisor)
        try:
            starting.cancel()
            _, pending = await asyncio.wait({starting}, timeout=20.0)
            assert not pending, "the cancelled start never returned"
            assert starting.cancelled()
            assert all(child.process.poll() is not None for child in children)
            assert manager.events == ["acquire", "release"]
            assert supervisor.snapshot()["state"] == "idle"
        finally:
            unblock_and_reap(children)

    asyncio.run(scenario())


async def test_service_close_during_a_real_cold_load_is_bounded_and_ends_the_reader(
    tmp_path: Path, mode: Any
) -> None:
    mode("slow_init")
    # A close timeout far above the bound asserted below: a child sent ``shutdown`` while still
    # loading would wait for that timeout, so only a kill without ``shutdown`` is fast enough.
    settings = settings_for(
        "ocr",
        api__cleanup_timeout_seconds=0.5,
        worker_close_timeout_seconds=30.0,
        worker_start_timeout_seconds=20.0,
    )
    supervisor = make(tmp_path, settings)
    service = OcrService(settings, supervisor)
    reading = asyncio.ensure_future(service.read([uri()]))
    children = await children_loading(supervisor)
    closing = asyncio.ensure_future(service.close())
    try:
        _, pending = await asyncio.wait({closing}, timeout=15.0)
        assert not pending, "close never returned during the load"
        await closing
        assert all(child.process.poll() is not None for child in children)
        assert supervisor.snapshot()["state"] == "idle" and service.state == "closed"
    finally:
        unblock_and_reap(children)
    assert await code_of(reading) in {"service_closed", "request_timeout"}


def test_a_two_worker_start_where_one_refuses_while_the_other_loads_fails_bounded(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode(["refuse_start", "slow_init"])

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = make(tmp_path, gpu_workers(2), lease_manager=manager)
        starting = asyncio.ensure_future(supervisor.start())
        children = await children_loading(supervisor, count=2, settle=0.2)
        try:
            _, pending = await asyncio.wait({starting}, timeout=20.0)
            assert not pending, "the start never returned while a sibling was still loading"
            error = starting.exception()
            assert isinstance(error, OcrError) and error.code == "setup_refused"
            assert all(child.process.poll() is not None for child in children)
            assert manager.events == ["acquire", "release"]
            assert supervisor.snapshot()["state"] == "idle"
        finally:
            unblock_and_reap(children)

    asyncio.run(scenario())


def test_a_second_waiter_on_a_dead_stream_ends_with_the_first(tmp_path: Path) -> None:
    child = sup.WorkerChild(
        sup.WorkerSpec(0, None, {}),
        [sys.executable, "-c", "import time; time.sleep(600)"],
        {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        tmp_path,
        generation=1,
        frame_limit=1024,
    )
    codes: list[str] = []

    def wait() -> None:
        try:
            child._receive(frozenset({"ready"}))
        except OcrError as error:
            codes.append(error.code)

    waiters = [threading.Thread(target=wait, daemon=True) for _ in range(2)]
    try:
        for waiter in waiters:
            waiter.start()
        time.sleep(0.3)
        assert child.kill()  # one end-of-stream marker, two waiters
        for waiter in waiters:
            waiter.join(timeout=10.0)
        assert not any(waiter.is_alive() for waiter in waiters)
        assert codes == ["worker_protocol_error"] * 2
    finally:
        unblock_and_reap([child])


def test_a_worker_outside_the_job_of_its_front_is_refused_and_reaped(
    tmp_path: Path, mode: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class EmptyJob:
        def process_ids(self, **_: Any) -> tuple[int, ...]:
            return ()

        def close(self) -> None:
            return None

    seen: list[sup.WorkerChild] = []
    real_handshake = sup.WorkerChild.handshake

    def handshake(self: sup.WorkerChild, timeout: float) -> None:
        seen.append(self)
        if self._job is None:  # no Job on this platform: stand one in
            self._job = cast(Any, EmptyJob())
        real_handshake(self, timeout)

    if sys.platform == "win32":
        monkeypatch.setattr(WindowsJob, "process_ids", lambda self, **_: ())
    monkeypatch.setattr(sup.WorkerChild, "handshake", handshake)

    async def scenario() -> None:
        supervisor = make(tmp_path)
        with pytest.raises(OcrError) as caught:
            await supervisor.start()
        assert caught.value.code == "worker_protocol_error"
        assert seen and all(child.process.poll() is not None for child in seen)
        assert not any(
            sup.process_alive(child.worker_pid) for child in seen if child.worker_pid is not None
        )
        assert supervisor.snapshot()["state"] == "idle"

    asyncio.run(scenario())


@pytest.mark.parametrize("unreapable", [1, 2], ids=["old_worker", "successor"])
def test_a_strand_that_leaves_no_live_slot_refuses_waiters_by_name_and_keeps_the_lease(
    tmp_path: Path,
    mode: Any,
    cuda_free: None,
    monkeypatch: pytest.MonkeyPatch,
    unreapable: int,
) -> None:
    mode("crash")
    real_reap = sup.WorkerChild.reap

    def reap(self: sup.WorkerChild) -> bool:
        real_reap(self)  # the process really ends; only the proof is withheld
        return self.generation != unreapable

    monkeypatch.setattr(sup.WorkerChild, "reap", reap)

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        refuse_successors(supervisor)
        # The second request waits for the only slot: it is refused at once, not at its deadline.
        outcomes = await asyncio.wait_for(
            asyncio.gather(run_one(supervisor), run_one(supervisor), return_exceptions=True), 20.0
        )
        codes = sorted(cast(OcrError, outcome).code for outcome in outcomes)
        assert codes == ["cleanup_failed", "worker_protocol_error"]
        snapshot = supervisor.snapshot()
        assert (snapshot["state"], snapshot["failure"]) == ("stranded", "cleanup_failed")
        assert snapshot["lease_held"] and manager.events == ["acquire"]
        for call in (run_one(supervisor), supervisor.start()):
            with pytest.raises(OcrError) as caught:
                await asyncio.wait_for(call, 5.0)
            assert caught.value.code == "cleanup_failed"

    asyncio.run(scenario())


def test_a_slot_not_restored_because_another_child_is_stranded_fails_the_instance_by_name(
    tmp_path: Path, mode: Any, cuda_free: None
) -> None:
    mode("crash")

    async def scenario() -> None:
        manager = RecordingManager([])
        supervisor = gpu_supervisor(tmp_path, manager)
        await supervisor.start()
        supervisor._stranded.append(supervisor._children[0])  # a child that could not be reaped
        outcomes = await asyncio.wait_for(
            asyncio.gather(run_one(supervisor), run_one(supervisor), return_exceptions=True), 20.0
        )
        codes = sorted(cast(OcrError, outcome).code for outcome in outcomes)
        assert codes == ["cleanup_failed", "worker_protocol_error"]
        snapshot = supervisor.snapshot()
        assert (snapshot["state"], snapshot["failure"]) == ("stranded", "cleanup_failed")
        assert snapshot["lease_held"] and manager.events == ["acquire"]

    asyncio.run(scenario())


def test_a_hard_killed_front_does_not_leave_a_busy_worker_behind(tmp_path: Path) -> None:
    probe = ROOT / "tests" / "support" / "ocr_front_probe.py"
    front = subprocess.Popen(
        [sys.executable, "-B", str(probe), str(tmp_path)],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    worker: int | None = None
    try:
        assert front.stdout is not None
        line = bounded_readline(front.stdout, what="the OCR front's WORKER line")
        assert line.startswith("WORKER "), line
        worker = int(line.split()[1])
        assert sup.process_alive(worker)
        front.kill()  # no shutdown frame, no cleanup: the operating system must end the worker
        front.wait(timeout=30)
        deadline = time.monotonic() + 20.0
        while sup.process_alive(worker) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not sup.process_alive(worker)
    finally:
        if front.poll() is None:
            front.kill()
            front.wait(timeout=30)
        if worker is not None and sup.process_alive(worker):
            with suppress(ProcessLookupError):
                os.kill(worker, signal.SIGTERM)  # a failed assertion must not leave the worker


def test_the_worker_is_inside_the_job_of_its_front_on_windows(tmp_path: Path, mode: Any) -> None:
    if sys.platform != "win32":
        pytest.skip("Job objects exist on Windows only")

    async def scenario() -> None:
        supervisor = make(tmp_path)
        await supervisor.start()
        child = supervisor._children[0]
        assert child._job is not None and child.worker_pid in child._job.process_ids()
        await supervisor.stop()
        assert child._job is None  # closed after the reap

    asyncio.run(scenario())


@pytest.mark.parametrize("area", [".venv", "models", "runs", ".secrets", ".cache", ".tmp"])
def test_a_resolved_venv_inside_a_writable_or_evidence_area_is_refused(
    tmp_path: Path, area: str
) -> None:
    from image_correction.ocr_settings import check_resolved_venv

    with pytest.raises(ValueError):
        check_resolved_venv(tmp_path, tmp_path / area / "reader")
    check_resolved_venv(tmp_path, tmp_path / "ocr-venvs" / "surya")


@pytest.mark.skipif(os.name != "nt", reason="the filesystem is case-insensitive on Windows only")
@pytest.mark.parametrize("area", [".VENV", "Models", "RUNS", ".Secrets"])
def test_the_forbidden_venv_areas_are_matched_with_the_filesystem_case_rule(
    tmp_path: Path, area: str
) -> None:
    from image_correction.ocr_settings import check_resolved_venv

    with pytest.raises(ValueError):
        check_resolved_venv(tmp_path, tmp_path / area / "reader")


def test_a_venv_link_into_a_forbidden_area_is_setup_refused_before_anything_starts(
    tmp_path: Path, mode: Any
) -> None:
    target = tmp_path / "runs" / "venv"
    target.mkdir(parents=True)
    link = tmp_path / "ocr-venvs" / "surya"
    link.parent.mkdir()
    try:
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True)
        else:
            link.symlink_to(target, target_is_directory=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("links are unavailable here")

    async def scenario() -> None:
        settings = cpu_profile(venv_path="ocr-venvs/surya")
        supervisor = make(tmp_path, settings)
        with pytest.raises(OcrError) as caught:
            await supervisor.start()
        assert caught.value.code == "setup_refused"
        assert supervisor.snapshot()["slots_ready"] == 0

    asyncio.run(scenario())


def test_worker_specs_follow_the_profile_topology() -> None:
    gpu = profile("ocr-surya-h200")
    specs = sup.worker_specs(gpu, [Path("a"), Path("b")])
    assert len(specs) == gpu.resources.worker_count
    assert [spec.gpu_id for spec in specs] == [
        gpu_id for gpu_id in gpu.resources.gpu_ids for _ in range(gpu.resources.workers_per_gpu)
    ]
    first = specs[0].config
    assert first["device"] == "cuda"
    assert first["cap_bytes"] == gpu.worker_vram_cap_bytes(first["gpu_id"])
    assert first["weights"] == ["a", "b"]
    cpu = sup.worker_specs(cpu_profile(workers=3), [Path("a")])
    assert [
        (spec.slot, spec.gpu_id, spec.config["device"], spec.config["cap_bytes"]) for spec in cpu
    ] == [
        (0, None, "cpu", 0),
        (1, None, "cpu", 0),
        (2, None, "cpu", 0),
    ]


def test_init_config_carries_the_reader_block_and_dtype() -> None:
    surya = sup.worker_init_config(profile(), [Path("a")], None)
    assert surya["settings"]["recognition_batch_size"] == 8
    assert surya["dtype"] == "float32" and surya["attention"] == "eager"
    paddle = sup.worker_init_config(profile("ocr-paddle-cpu"), [Path("a")], None)
    assert paddle["settings"]["task"] == "ocr" and paddle["settings"]["use_cache"] is True
