"""OCR supervisor lifecycle with a labelled fake worker running the real frame loop.

The double (``tests/support/fake_ocr_worker.py``) is a real subprocess speaking the real
``ocr-worker-1`` protocol; it proves ordering, kill, restart and release behaviour, never
reader quality. Real readers are covered by the bounded CPU smoke recorded in the task file.
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from PIL import Image

from image_correction import ocr_supervisor as sup
from image_correction.gpu_lease import GpuLeaseTimeoutError
from image_correction.ocr_artifacts import VerifiedWeights
from image_correction.ocr_contracts import OcrError
from image_correction.ocr_image import PreparedImage
from image_correction.ocr_settings import OcrSettings
from image_correction.paths import ProjectPaths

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
    """Select the fake worker's behaviour for children started afterwards."""
    chosen = {"value": "ok"}
    original = sup.worker_init_config

    def patched(settings: OcrSettings, components: Any, gpu_id: int | None) -> dict[str, Any]:
        config = original(settings, components, gpu_id)
        config["settings"] = {**config["settings"], "mode": chosen["value"]}
        return config

    monkeypatch.setattr(sup, "worker_init_config", patched)
    monkeypatch.setattr(sup, "child_environment", _environment(sup.child_environment))

    def select(value: str) -> None:
        chosen["value"] = value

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
    from image_correction.ocr_environment import child_environment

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
