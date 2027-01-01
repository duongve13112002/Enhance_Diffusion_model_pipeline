"""Lifecycle and deadline regressions for LIFEREV-01 through LIFEREV-04."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from image_correction import qwen_process_custody
from image_correction import sam3_process_ownership as ownership
from image_correction.config import (
    CorrectionServiceSettings,
    GenerationDeadlineSettings,
    ManagedServiceApiSettings,
    VisionServiceSettings,
)
from image_correction.generation_pipeline import GenerationPipelineError, GenerationSubmission
from image_correction.gpu_lease import GpuLeaseTimeoutError
from image_correction.paths import ProjectPathError, managed_environment_paths
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.test_afix_lifecycle import settings_for_clock
from tests.unit.test_qwen_process_custody import PROJECT, PYTHON, _command, _environment, _manager
from tests.unit.test_sam3_process_ownership import fake_kernel


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launch implementation with API double")
@pytest.mark.parametrize("failure", ["association", "resume", "after_resume", "finalization"])
def test_liferev01_post_create_failures_preserve_descendant_wait_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    kernel = fake_kernel(monkeypatch)
    monkeypatch.setattr(ownership, "sys", sys)
    job = ownership.WindowsJob(retain_reap_handle=True)
    events: list[str] = []
    alive = False
    thread_failed = False
    root, thread, descendant = 901, 902, 903

    def create(*args):
        nonlocal alive
        alive = True
        args[-1]._obj.hProcess = root
        args[-1]._obj.hThread = thread
        args[-1]._obj.dwProcessId = 12
        return 1

    def close(handle):
        nonlocal thread_failed
        if handle == thread and failure == "after_resume" and not thread_failed:
            thread_failed = True
            return 0
        if handle == job._handle:
            events.append("close-job")
        return 1

    def terminate(*_):
        nonlocal alive
        events.append("terminate")
        alive = False
        return 1

    def capture():
        events.append("capture")
        job._reap_handles = [descendant] if failure in {"after_resume", "finalization"} else []

    def wait(handle, _milliseconds):
        events.append(f"wait-{handle}")
        return 0x102 if handle == root and alive else 0

    def finish_attributes(*_):
        if failure == "finalization":
            raise OSError("fixture finalization failure")

    def initialize(_buffer, _count, _flags, size):
        size._obj.value = 32
        return 1

    def associated(_process, _job, flag):
        flag._obj.value = int(failure != "association")
        return 1

    def exit_status(_process, status):
        status._obj.value = 0
        return 1

    monkeypatch.setattr(ownership, "_configure_windows_spawn_api", lambda _: None)
    monkeypatch.setattr(
        ownership,
        "_validate_windows_launch",
        lambda *_, **__: (PYTHON, tmp_path, "fixture command", "fixture environment"),
    )
    for name, callback in {
        "InitializeProcThreadAttributeList": initialize,
        "UpdateProcThreadAttribute": lambda *_: 1,
        "CreateProcessW": create,
        "IsProcessInJob": associated,
        "ResumeThread": lambda _: 0 if failure == "resume" else 1,
        "CloseHandle": close,
        "GetExitCodeProcess": exit_status,
        "TerminateProcess": terminate,
        "TerminateJobObject": terminate,
        "WaitForSingleObject": wait,
        "DeleteProcThreadAttributeList": finish_attributes,
    }.items():
        setattr(kernel, name, callback)
    monkeypatch.setattr(job, "process_ids", lambda: (12, 13) if alive else ())
    monkeypatch.setattr(job, "_active_processes", lambda: int(alive and failure != "association"))
    monkeypatch.setattr(job, "_retain_reap_processes", capture)
    with pytest.raises(ownership.ProcessOwnershipError):
        job.spawn_project_python(
            project_root=tmp_path,
            argv=(str(PYTHON),),
            cwd=tmp_path,
            env={"TEMP": str(tmp_path)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0,
            cleanup_timeout_seconds=1.0,
        )
    assert job._handle is not None, "launch failure discarded the custodian's Job handle"
    job.reap_tree(None, seconds=1.0, poll_seconds=0.01)
    assert events.index("capture") < events.index("terminate")
    if failure in {"after_resume", "finalization"}:
        assert events.index("wait-903") < events.index("close-job")
    assert events[-2:] == ["wait-901", "close-job"]


@pytest.mark.skipif(
    sys.platform != "win32", reason="real Windows custodian and owned dummy replicas"
)
@pytest.mark.parametrize("kind", ["spawn", "stop"])
def test_liferev02_inflight_replica_timeout_keeps_peer_and_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    receive = qwen_process_custody._receive
    delay = threading.Event()
    reply_held = threading.Event()
    allow_reply = threading.Event()

    def receive_with_delay(source):
        reply = receive(source)
        if delay.is_set():
            delay.clear()
            reply_held.set()
            assert allow_reply.wait(5)
        return reply

    monkeypatch.setattr(qwen_process_custody, "_receive", receive_with_delay)
    environment = _environment(tmp_path)
    custody = qwen_process_custody.WindowsQwenCustody(
        PYTHON,
        PROJECT,
        environment,
        seconds=10.0,
        shutdown_seconds=2.0,
        poll_seconds=0.02,
        lease=(_manager(tmp_path, 3.0), (0, 1)),
    )
    healthy, late, queued, never_started = (custody.register() for _ in range(4))
    try:
        healthy.start(_command(tmp_path, "worker", "healthy"), environment, seconds=5.0)
        queued.start(_command(tmp_path, "worker", "queued"), environment, seconds=5.0)
        if kind == "stop":
            late.start(_command(tmp_path, "worker", "late"), environment, seconds=5.0)
        delay.set()
        with pytest.raises(ownership.ProcessOwnershipError):
            if kind == "spawn":
                late.start(_command(tmp_path, "worker", "late"), environment, seconds=0.4)
            else:
                late.stop(seconds=0.4)
        assert reply_held.is_set(), "the selected command must have reached the custodian"
        assert not custody._closed, "one replica deadline closed the shared custodian pipe"
        with pytest.raises(ownership.ProcessOwnershipError):
            queued.stop(seconds=0.05)
        with pytest.raises(ownership.ProcessOwnershipError):
            never_started.start(
                _command(tmp_path, "worker", "never-started"), environment, seconds=0.05
            )
        allow_reply.set()
        next_replica = custody.register()
        next_replica.start(_command(tmp_path, "worker", "next"), environment, seconds=5.0)
        assert late.poll() == queued.poll() == 0
        assert never_started.pid is None
        assert healthy.poll() is None
        assert next_replica.pid != healthy.pid
        with pytest.raises(GpuLeaseTimeoutError):
            _manager(tmp_path, 0.05).acquire((0, 1))
        next_replica.stop(seconds=3.0)
        late.stop(seconds=3.0)  # Scoped recovery makes caller retries idempotent.
        healthy.stop(seconds=3.0)
    finally:
        allow_reply.set()
        custody.finish(seconds=6.0)


@pytest.mark.parametrize("kind", ["cache", "temp"])
@pytest.mark.parametrize("target", [".", "peer"])
def test_liferev03_named_scope_cannot_resolve_to_base_or_peer(
    tmp_path: Path, kind: str, target: str
) -> None:
    cache, temp = tmp_path / ".cache" / "chosen", tmp_path / ".tmp" / "chosen"
    base = cache if kind == "cache" else temp
    destination = base / target
    destination.mkdir(parents=True)
    alias = base / "vlm"
    if os.name == "nt":
        subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(destination)],
            check=True,
            timeout=10,
            capture_output=True,
        )
    else:
        alias.symlink_to(destination, target_is_directory=True)
    try:
        with pytest.raises(ProjectPathError):
            managed_environment_paths(tmp_path, cache, temp, "vlm")
    finally:
        if os.name == "nt":
            alias.rmdir()
        else:
            alias.unlink()


@pytest.mark.parametrize(
    "validator", [ManagedServiceApiSettings, VisionServiceSettings, CorrectionServiceSettings]
)
@pytest.mark.parametrize("service_id", ["con", "vlm."])
def test_liferev03_profile_refuses_nonportable_service_id(validator, service_id: str) -> None:
    with pytest.raises(ValueError):
        validator.validate_service_id(service_id)


def _deadline_settings(seconds: int):
    values = settings_for_clock().deadlines.model_dump()
    values["job_seconds"] = seconds
    return pipeline_settings(deadlines=GenerationDeadlineSettings.model_validate(values))


@pytest.mark.asyncio
@pytest.mark.parametrize("seconds", [int(WAIT_PLATFORM_MAX_SECONDS) + 1, 2147500])
async def test_liferev04_large_representable_budget_is_exact(tmp_path: Path, seconds: int) -> None:
    service, stages, _ = make_service(
        tmp_path, settings=_deadline_settings(seconds), clock=lambda: NOW, monotonic=lambda: 0.0
    )
    observed = []

    async def observe(context):
        observed.append(context.deadline_monotonic)

    stages.on_plan = observe
    try:
        job, _ = await service.submit(
            actor_id="actor",
            idempotency_key="job",
            submission=GenerationSubmission(prompt=stages.plan_text),
        )
        await asyncio.wait_for(service.wait_idle(), timeout=5)
        job = await service.get("actor", job.job_id)
        assert job.deadline_at == NOW + timedelta(seconds=seconds)
        assert observed == [seconds]
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_liferev04_unrepresentable_expiry_is_refused_before_create(tmp_path: Path) -> None:
    service, stages, store = make_service(
        tmp_path, settings=_deadline_settings(10**14), clock=lambda: NOW, monotonic=lambda: 0.0
    )
    try:
        with pytest.raises(GenerationPipelineError) as failure:
            await service.submit(
                actor_id="actor",
                idempotency_key="job",
                submission=GenerationSubmission(prompt=stages.plan_text),
            )
        assert failure.value.code == "job_deadline_unrepresentable"
        assert store.count_open() == 0
        assert not stages.calls.get("plan")
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_liferev04_stage_keeps_its_logical_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seconds = int(WAIT_PLATFORM_MAX_SECONDS) + 1
    service, _, _ = make_service(tmp_path)
    timeout = asyncio.timeout
    delays = []

    def capture(delay):
        delays.append(delay)
        return timeout(delay)

    async def complete():
        return "finished"

    try:
        with monkeypatch.context() as context:
            context.setattr(asyncio, "timeout", capture)
            assert await service._within_stage("fixture", seconds, complete) == "finished"
        assert delays == [seconds]
    finally:
        await service.aclose()
