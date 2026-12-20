"""Owned Windows CPU processes and Linux contracts for Qwen GPU custody."""

from __future__ import annotations

import io
import math
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import image_correction
from image_correction import gpu_lease, qwen_process_custody, qwen_service
from image_correction.gpu_lease import (
    ExecutionGpuLeases,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
)
from image_correction.linux_process_ownership import LinuxOwnedProcess
from image_correction.paths import ProjectPaths
from image_correction.qwen_process_custody import WindowsProcessMonitor
from image_correction.resources import ResourceFootprint, ResourceManager, SharedGpu, WarmBudgets
from image_correction.sam3_process_ownership import ProcessOwnershipError, WindowsJob
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS

PYTHON = Path(sys.executable)
PROJECT = PYTHON.parents[2]
WORKTREE = Path(__file__).resolve().parents[2]


def _wait(path: Path, seconds: float) -> None:
    limit = time.monotonic() + seconds
    while not path.exists():
        if time.monotonic() >= limit:
            raise TimeoutError(path.name)
        time.sleep(0.02)


def _record_pid(path: Path) -> None:
    temporary = path.with_suffix(".pending")
    temporary.write_text(str(os.getpid()), encoding="ascii")
    temporary.replace(path)


def _environment(root: Path) -> dict[str, str]:
    names = ("SystemRoot", "WINDIR")
    return {
        **{name: os.environ[name] for name in names if name in os.environ},
        "PYTHONPATH": (WORKTREE / "src").as_posix(),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "TEMP": str(root),
        "TMP": str(root),
    }


def _manager(root: Path, seconds: float) -> GpuLeaseManager:
    return GpuLeaseManager(GpuLeasePolicy("host_lease", root / "leases", seconds))


def _config() -> qwen_service.QwenServerConfig:
    return qwen_service.QwenServerConfig(
        executable_path=PYTHON,
        model_path=PYTHON,
        mmproj_path=PYTHON,
        thinking=False,
        reasoning_budget_tokens=0,
        host="127.0.0.1",
        port=8080,
        model_alias="owned-dummy",
        context_size=8,
        parallel_slots=1,
        gpu_layers=0,
        device=None,
        image_min_tokens=1,
        image_max_tokens=2,
        startup_timeout_seconds=10.0,
        shutdown_timeout_seconds=2.0,
        poll_interval_seconds=0.02,
        probe_timeout_seconds=1.0,
        mmproj_offload=False,
    )


@contextmanager
def _fixture_supervisor(root: Path) -> Iterator[None]:
    cls = qwen_service.QwenServerSupervisor
    with (
        patch.object(qwen_service.QwenServerConfig, "validate", return_value=_config()),
        patch.object(cls, "_require_available_port", return_value=None),
        patch.object(cls, "_runtime_environment", return_value=_environment(root)),
    ):
        yield


def _warm_pool(
    root: Path, config: qwen_service.QwenServerConfig, *, native: bool
) -> ResourceManager:
    leases = ExecutionGpuLeases(_manager(root, 3.0), (0, 1), ())
    return ResourceManager(
        allow_warm_pool=True,
        idle_grace_seconds=5,
        budgets=WarmBudgets(
            max_resident=2,
            ram_budget_bytes=4,
            vram_budget_bytes=4,
            cpu_threads_budget=4,
        ),
        shared_gpu=SharedGpu(leases, 0.02),
        acquire_shared_gpu=(
            lambda deadline: qwen_service._windows_custody(
                ProjectPaths(PROJECT),
                config,
                _environment(root),
                lease=(leases.manager, leases.gpu_ids),
                deadline=deadline,
            )
        )
        if native
        else None,
    )


def _command(root: Path, role: str, name: str) -> tuple[str, ...]:
    return str(PYTHON), "-B", __file__, role, str(root), name


def _owner(root: Path, mode: str) -> None:
    config = _config()
    pool = _warm_pool(root, config, native=True) if mode == "warm" else None
    replicas = ("replica-a", "replica-b") if pool is not None else ("replica-a",)
    with _fixture_supervisor(root), ExitStack() as running:
        for name in replicas:
            with patch.object(
                qwen_service.QwenServerConfig,
                "command",
                return_value=_command(root, "worker", name),
            ):
                supervisor = qwen_service.QwenServerSupervisor(
                    ProjectPaths(PROJECT),
                    config,
                    readiness_probe=lambda *_: True,
                    gpu_lease=(
                        GpuLeaseManager(GpuLeasePolicy("dedicated", root / "leases", None))
                        if mode == "dedicated"
                        else _manager(root, 3.0),
                        (0,),
                    )
                    if pool is None
                    else None,
                    residency=None if pool is None else (pool, name),
                )
                if pool is not None:
                    pool.register(
                        name,
                        start=supervisor.start,
                        stop=supervisor.resident_stop,
                        footprint=ResourceFootprint(ram_bytes=1, vram_bytes=1, cpu_threads=1),
                    )
                running.enter_context(supervisor.lease())
            assert supervisor.owned_pid is not None
        _record_pid(root / "owner_ready")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not (root / "owner_exit").exists():
            if (root / "owner_crash").exists():
                os._exit(91)
            time.sleep(0.02)
    if pool is not None:
        pool.close()


def _child(root: Path, role: str, name: str) -> None:
    if role == "worker":
        subprocess.Popen(
            _command(root, "descendant", name),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_environment(root),
        )
    _record_pid(root / f"{name}-{role}")
    with suppress(TimeoutError):
        _wait(root / "children_exit", 20)


@pytest.mark.skipif(sys.platform != "win32", reason="native Windows Job and byte-range locks")
@pytest.mark.parametrize("mode", ["direct", "dedicated", "warm"])
def test_supervisor_death_keeps_host_lease_until_entire_owned_job_reaps(
    tmp_path: Path,
    mode: str,
) -> None:
    assert (
        Path(image_correction.__file__).resolve() == WORKTREE / "src/image_correction/__init__.py"
    )
    owner = subprocess.Popen(_command(tmp_path, "owner", mode), env=_environment(tmp_path))
    monitors: list[WindowsProcessMonitor] = []
    ids = (0, 1) if mode == "warm" else (0,)
    replicas = ("replica-a", "replica-b") if mode == "warm" else ("replica-a",)
    try:
        _wait(tmp_path / "owner_ready", 15)
        for name in replicas:
            for role in ("worker", "descendant"):
                marker = tmp_path / f"{name}-{role}"
                _wait(marker, 5)
                monitors.append(WindowsProcessMonitor(int(marker.read_text(encoding="ascii"))))
        assert all(monitor.poll() is None for monitor in monitors)
        for gpu in ids:
            with pytest.raises(GpuLeaseTimeoutError):
                _manager(tmp_path, 0.15).acquire((gpu,))
        (tmp_path / "owner_crash").touch()
        assert owner.wait(timeout=5) == 91
        print(f"Owned supervisor {int((tmp_path / 'owner_ready').read_text(encoding='ascii'))}")
        with _manager(tmp_path, 5.0).acquire(ids):
            assert all(monitor.poll() == 0 for monitor in monitors), (
                "peer acquired the actual lock before the entire owned Job exited"
            )
    finally:
        (tmp_path / "children_exit").touch()
        (tmp_path / "owner_exit").touch()
        if owner.poll() is None:
            owner.wait(timeout=10)
        for monitor in monitors:
            monitor.close()


@pytest.mark.skipif(sys.platform != "win32", reason="native Windows Job and byte-range locks")
@pytest.mark.parametrize("with_gpu_lease", [True, False])
def test_windows_startup_rollback_reaps_descendants_before_unlock(
    tmp_path: Path, with_gpu_lease: bool
) -> None:
    replica = "rollback"
    monitors: list[WindowsProcessMonitor] = []
    manager = _manager(tmp_path, 3.0)

    def readiness(*_: object) -> bool:
        for role in ("worker", "descendant"):
            marker = tmp_path / f"{replica}-{role}"
            _wait(marker, 5)
            monitors.append(WindowsProcessMonitor(int(marker.read_text(encoding="ascii"))))
        if with_gpu_lease:
            assert manager.snapshot()["held_gpu_ids"] == [0]
            with pytest.raises(GpuLeaseTimeoutError):
                _manager(tmp_path, 0.05).acquire((0,))
        return False

    try:
        with (
            _fixture_supervisor(tmp_path),
            patch.object(
                qwen_service.QwenServerConfig,
                "command",
                return_value=_command(tmp_path, "worker", replica),
            ),
        ):
            # A single readiness attempt is abandoned after creating the real owned tree.
            cancel = qwen_service.threading.Event()

            def cancel_after_probe(*args: object) -> bool:
                result = readiness(*args)
                cancel.set()
                return result

            supervisor = qwen_service.QwenServerSupervisor(
                ProjectPaths(PROJECT),
                _config(),
                readiness_probe=cancel_after_probe,
                gpu_lease=(manager, (0,)) if with_gpu_lease else None,
            )
            with pytest.raises(qwen_service.QwenServiceError, match="cancelled"):
                supervisor.start(cancel_event=cancel)
        assert len(monitors) == 2
        assert manager.snapshot()["held_gpu_ids"] == []
        with _manager(tmp_path, 1.0).acquire((0,)):
            assert all(monitor.poll() == 0 for monitor in monitors)
    finally:
        (tmp_path / "children_exit").touch()
        for monitor in monitors:
            monitor.close()


def test_windows_reap_timeout_keeps_job_handle_until_empty_proof() -> None:
    job = object.__new__(WindowsJob)
    job._handle = 1
    job._reap_handles = []
    with (
        patch.object(job, "_active_processes", return_value=1),
        patch.object(job, "terminate") as terminate,
        patch.object(job, "close") as close,
    ):
        with pytest.raises(ProcessOwnershipError, match="remains active"):
            job.reap_tree(None, seconds=0.005, poll_seconds=0.001)
        terminate.assert_called_once()
        close.assert_not_called()
    with (
        patch.object(job, "_active_processes", return_value=0),
        patch.object(job, "close") as close,
    ):
        job.reap_tree(None, seconds=0.005, poll_seconds=0.001)
        close.assert_called_once()


@pytest.mark.parametrize("fail_after_assignment", [False, True])
def test_custodian_reaps_registered_jobs_before_releasing_actual_lease_contract(
    tmp_path: Path,
    fail_after_assignment: bool,
) -> None:
    events: list[str] = []

    class Lease:
        def release(self) -> None:
            events.append("release")

    class Job:
        def __init__(self, *, retain_reap_handle: bool) -> None:
            assert retain_reap_handle

        def spawn_project_python(self, **kwargs):
            events.append("spawn")
            assert kwargs["cleanup_timeout_seconds"] == 2.5
            if fail_after_assignment:
                raise ProcessOwnershipError("fixture startup failed")
            return SimpleNamespace(pid=12)

        def reap_tree(self, process, *, seconds: float, poll_seconds: float) -> None:
            assert (process is None) == fail_after_assignment
            assert seconds == 2.5 and poll_seconds == 0.025
            assert "release" not in events
            events.append("reap")

    source = io.BytesIO(
        qwen_process_custody._encode_custodian_frame({"shutdown": 2.5, "poll": 0.025})
        + qwen_process_custody._encode_custodian_frame(
            {
                "kind": "spawn",
                "id": 1,
                "serial": 1,
                "deadline": time.monotonic() + 3,
                "argv": [str(PYTHON)],
                "env": {},
                "native": False,
            }
        )
    )
    sink = io.BytesIO()
    with (
        patch.object(qwen_process_custody, "_acquire", return_value=Lease()),
        patch.object(qwen_process_custody, "WindowsJob", Job),
    ):
        qwen_process_custody._serve(source, sink, tmp_path)
    assert events == ["spawn", "reap", "release"]


@pytest.mark.parametrize("value", [None, 0, True, float("inf")])
def test_custodian_refuses_missing_or_invalid_shutdown_value(value: object, tmp_path: Path) -> None:
    source = io.BytesIO(
        qwen_process_custody._encode_custodian_frame(
            {
                "shutdown": "infinite" if value == float("inf") else value,
                "poll": 0.02,
            }
        )
    )
    with pytest.raises(ValueError, match="timeout"):
        qwen_process_custody._serve(source, io.BytesIO(), tmp_path)


@pytest.mark.parametrize("poll", [0.125, 2 * WAIT_PLATFORM_MAX_SECONDS])
def test_custodian_reap_retry_bounds_the_native_sleep(tmp_path: Path, poll: float) -> None:
    delays: list[float] = []
    reaps: list[float] = []

    class Job:
        def __init__(self, *, retain_reap_handle: bool) -> None:
            assert retain_reap_handle

        def spawn_project_python(self, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(pid=12)

        def reap_tree(self, process: object, *, seconds: float, poll_seconds: float) -> None:
            reaps.append(poll_seconds)
            if len(reaps) == 1:
                raise ProcessOwnershipError("fixture reap retry")

    source = io.BytesIO(
        qwen_process_custody._encode_custodian_frame({"shutdown": 2.5, "poll": poll})
        + qwen_process_custody._encode_custodian_frame(
            {
                "kind": "spawn",
                "id": 1,
                "serial": 1,
                "deadline": time.monotonic() + 3,
                "argv": [str(PYTHON)],
                "env": {},
                "native": False,
            }
        )
    )
    with (
        patch.object(qwen_process_custody, "_acquire", return_value=None),
        patch.object(qwen_process_custody, "WindowsJob", Job),
        patch.object(
            qwen_process_custody,
            "time",
            SimpleNamespace(monotonic=time.monotonic, sleep=delays.append),
        ),
    ):
        qwen_process_custody._serve(source, io.BytesIO(), tmp_path)
    assert reaps == [poll, poll]
    assert delays == [min(poll, WAIT_PLATFORM_MAX_SECONDS)]


@pytest.mark.parametrize("windows", [True, False])
@pytest.mark.parametrize("elapsed", [False, True])
def test_native_stop_shares_the_remaining_configured_budget(
    tmp_path: Path, windows: bool, elapsed: bool
) -> None:
    # Across this floating-point spacing boundary, (start + 4) - start exceeds 4.
    start = math.nextafter(2048.0, 0.0)
    clock = Mock(return_value=start)
    with _fixture_supervisor(tmp_path):
        supervisor = qwen_service.QwenServerSupervisor(
            ProjectPaths(PROJECT), _config(), clock=clock
        )
    budget = supervisor.maximum_stop_seconds
    assert (start + budget) - start > budget
    process = Mock(spec=qwen_service.WindowsQwenProcess if windows else LinuxOwnedProcess)
    custody = Mock(spec=qwen_service.WindowsQwenCustody)
    if elapsed:
        clock.side_effect = [100.0, 100.25, 100.5, 101.0]
    with (
        patch.object(supervisor, "_process", process),
        patch.object(supervisor, "_unleased_custody", custody),
        patch.object(supervisor, "_release_gpu_lease") as release,
    ):
        supervisor._stop_locked(deadline=101.0 if elapsed else None)
        assert supervisor._process is None and supervisor._unleased_custody is None
    expected = 0.75 if elapsed else budget
    if windows:
        process.stop.assert_called_once_with(seconds=expected)
    else:
        process.stop.assert_called_once_with(timeout=expected)
    custody.finish.assert_called_once_with(seconds=0.5 if elapsed else budget)
    release.assert_called_once_with(seconds=0.0 if elapsed else budget)


def test_native_expired_deadline_retains_custody(tmp_path: Path) -> None:
    with _fixture_supervisor(tmp_path):
        supervisor = qwen_service.QwenServerSupervisor(
            ProjectPaths(PROJECT), _config(), clock=lambda: 42.0
        )
    process = Mock(spec=LinuxOwnedProcess)
    with (
        patch.object(supervisor, "_process", process),
        patch.object(supervisor, "_release_gpu_lease") as release,
    ):
        with pytest.raises(qwen_service.QwenServiceError, match="shutdown deadline"):
            supervisor._stop_locked(deadline=41.0)
        assert supervisor._process is process and supervisor.stranded
        process.stop.assert_not_called()
        release.assert_not_called()


@pytest.mark.parametrize("mode", ["direct", "warm"])
def test_linux_native_guardian_receives_real_lease_descriptors_before_launch(
    tmp_path: Path,
    mode: str,
) -> None:
    class Guardian(LinuxOwnedProcess):
        worker_pid = 12

        def __init__(self) -> None:
            self.running = True

        def poll(self) -> int | None:
            return None if self.running else 0

        def stop(self, *, timeout: float | None = None) -> None:
            assert timeout is not None and 0 < timeout <= 4
            with pytest.raises(GpuLeaseTimeoutError):
                _manager(tmp_path, 0.05).acquire((0,))
            self.running = False

    config = _config()
    pool = _warm_pool(tmp_path, config, native=False) if mode == "warm" else None
    descriptors: list[int] = []

    def guardian(*, inherit_fds, guardian_python, **kwargs):
        descriptors.extend(inherit_fds)
        assert guardian_python == PYTHON
        assert kwargs["argv"][0] == str(PYTHON)
        assert all(os.fstat(fd).st_size >= 0 for fd in inherit_fds)
        return Guardian()

    with (
        _fixture_supervisor(tmp_path),
        patch.object(qwen_service, "sys", SimpleNamespace(platform="linux")),
        patch.object(gpu_lease, "sys", SimpleNamespace(platform="linux")),
        patch.object(qwen_service, "project_python", return_value=PYTHON),
        patch.object(qwen_service.LinuxOwnedProcess, "spawn", side_effect=guardian),
    ):
        supervisor = qwen_service.QwenServerSupervisor(
            ProjectPaths(PROJECT),
            config,
            readiness_probe=lambda *_: True,
            gpu_lease=(_manager(tmp_path, 3.0), (0,)) if pool is None else None,
            residency=None if pool is None else (pool, "replica"),
        )
        if pool is not None:
            pool.register(
                "replica",
                start=supervisor.start,
                stop=supervisor.resident_stop,
                footprint=ResourceFootprint(ram_bytes=1, vram_bytes=1, cpu_threads=1),
            )
        with supervisor.lease():
            assert supervisor.owned_pid == 12
            assert len(descriptors) == (2 if mode == "warm" else 1)
        if pool is not None:
            pool.close()
    with _manager(tmp_path, 1.0).acquire((0,)):
        pass


if __name__ == "__main__":
    if sys.argv[1] == "owner":
        _owner(Path(sys.argv[2]), sys.argv[3])
    else:
        _child(Path(sys.argv[2]), sys.argv[1], sys.argv[3])
