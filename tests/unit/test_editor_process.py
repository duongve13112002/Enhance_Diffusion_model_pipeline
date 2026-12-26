from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from test_flux2_editor import backend_config as flux_backend_config
from test_flux2_editor import flux_capabilities
from test_local_editor import backend_config, make_request, png

import image_correction.editor_process as process_module
from image_correction.concurrency import ServiceDeadlineError, WorkerStartupTimeoutError
from image_correction.editor_contracts import MaskTransport
from image_correction.editor_process import (
    EditorProcessAdapter,
    EditorProcessConfig,
    project_editor_environment,
)
from image_correction.editor_worker_protocol import (
    EditorWorkerProtocolError,
    minimum_result_frame_bytes,
)
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.owned_service_events import record_sink
from image_correction.reference_generation import ReferenceGenerationLimits
from image_correction.resource_envelope import ResourceAdmissionError
from image_correction.sam3_process_ownership import WindowsOwnedProcess
from tests.config_factories import make_editor_process_config
from tests.support.bounded_io import bounded_readline

_FIXTURE_PROGRAM = r"""
import sys
import threading
import time
from image_correction.editor_contracts import EditorResult, EditorResultStatus
from image_correction.editor_worker_protocol import (
    envelope,
    parse_requests,
    progress_payload,
    read_frame,
    read_frame_or_eof,
    report_frame,
    result_payload,
    write_frame,
)
from image_correction.sam3_worker_protocol import WorkerResidencyReport
mode = sys.argv[1]
generation = int(sys.argv[2])
limit = 1048576
if mode == 'crash':
    raise SystemExit(3)
if mode == 'malformed':
    sys.stdout.buffer.write(b'\x00\x00\x00\x02[]')
    raise SystemExit(0)
if mode == 'hang_startup':
    time.sleep(10)
    raise SystemExit(0)
payload = read_frame(sys.stdin.buffer, limit)
requests = parse_requests(
    payload,
    generation,
    max_image_bytes=1000000,
    max_request_body_bytes=2000000,
)
if mode == 'oom':
    error = envelope(generation, 'error', code='out_of_memory')
    write_frame(sys.stdout.buffer, error, limit)
    raise SystemExit(1)
if mode == 'progress_before_ready':
    step = progress_payload(generation, steps_completed=1, call_step=1, total_steps=None)
    write_frame(sys.stdout.buffer, step, limit)
if mode not in {'result_without_ready', 'progress_before_ready'}:
    write_frame(sys.stdout.buffer, envelope(generation, 'ready'), limit)
if mode == 'progress':
    for index in (1, 2, 3):
        time.sleep(0.05)
        step = progress_payload(
            generation, steps_completed=index, call_step=index, total_steps=3
        )
        write_frame(sys.stdout.buffer, step, limit)
if mode == 'hang':
    time.sleep(10)
    raise SystemExit(0)
while True:
    results = [
        EditorResult(
            request_id=item.request_id,
            capability_id=item.capabilities.capability_id,
            status=EditorResultStatus.FAILED,
            reason_codes=('fixture_result',),
        )
        for item in requests
    ]
    write_frame(sys.stdout.buffer, result_payload(results, generation), limit)
    if mode not in {'persistent', 'persistent_no_report'}:
        break
    if mode == 'persistent':
        report = WorkerResidencyReport(4096, None, None, None)
        write_frame(sys.stdout.buffer, report_frame(generation, report), limit)
    follow_up = read_frame_or_eof(sys.stdin.buffer, limit)
    if follow_up is None:
        break
    requests = parse_requests(
        follow_up,
        generation,
        max_image_bytes=1000000,
        max_request_body_bytes=2000000,
    )
if mode == 'slow_exit':
    # CPU work, not a sleep: an exit with a known minimum cost, like a heavy runtime's.
    started = time.process_time()
    while time.process_time() - started < 0.3:
        pass
if mode == 'linger':
    threading.Event().wait()
"""

CI_NORMAL_CHILD_DEADLINE_SECONDS = 12.0
# Test-only bound on reaping a fixture child after the kill signal. The Linux guardian's
# total cleanup deadline includes it, and 0.5 s expired on a 2-core CI runner shared by
# two pytest-xdist workers (decision 118). It is an upper bound, so a fast reap stays fast.
# It also bounds the graceful exit after a result: a child still running when that wait ends is
# terminated (exit code 1 on Windows). Interpreter shutdown took up to 0.48 s on a loaded host.
CI_CHILD_CLEANUP_SECONDS = 3.0

_OWNED_DESCENDANT_PROGRAM = (
    "import os, subprocess, sys; "
    "child=subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], "
    "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
    "print(os.getpid(), child.pid, flush=True); child.wait()"
)


class FixtureProcess(EditorProcessAdapter):
    def __init__(self, root: Path, mode: str = "normal", *, persistent: bool = False) -> None:
        super().__init__(
            make_editor_process_config(
                project_root=root,
                backend=backend_config(root, max_output_bytes=100_000),
                max_image_bytes=1_000_000,
                max_request_body_bytes=2_000_000,
                max_frame_bytes=1_048_576,
                max_output_bytes=100_000,
                max_batch_size=2,
                startup_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS,
                request_timeout_seconds=5.0,
                shutdown_seconds=CI_CHILD_CLEANUP_SECONDS,
                kill_seconds=CI_CHILD_CLEANUP_SECONDS,
                cpu_threads=1,
                persistent=persistent,
            )
        )
        self.mode = mode
        self.children: list[subprocess.Popen[bytes] | WindowsOwnedProcess] = []

    def _command(self, generation: int) -> list[str]:
        executable = (
            self.config.project_root
            / ".venv"
            / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        )
        return [str(executable), "-c", _FIXTURE_PROGRAM, self.mode, str(generation)]

    def _start(self, *, deadline: float | None = None):
        process = super()._start(deadline=deadline)
        self.children.append(process)
        return process


@pytest.fixture(autouse=True)
def worker_logs_under_the_test_directory(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Keep the fixture workers' logs out of the tracked project's ``runs/`` tree.

    The adapter writes ``runs/editor-worker-logs/worker-<id>.log`` below its project root, which
    the fixture needs to be the real root (its ``.venv`` interpreter). Only that one directory is
    redirected, into the per-test directory the ``project_tmp`` fixture removes at teardown.
    """

    logs = project_tmp / "editor-worker-logs"
    resolve = process_module.resolve_project_path

    def redirected(root: str | Path, candidate: str | Path, **kwargs: bool) -> Path:
        if candidate == "runs/editor-worker-logs":
            candidate = logs
        return resolve(root, candidate, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(process_module, "resolve_project_path", redirected)
    return logs


@pytest.fixture
def requires_project_venv(project_root: Path) -> None:
    """Skip a test that launches the real project interpreter when it is absent.

    A git worktree reuses the canonical .venv read-only and has none of its own
    (AGENTS.md section 4); CI and the canonical checkout always have one.
    """

    if not (project_root / ".venv").exists():
        pytest.skip("needs the project-root .venv interpreter (absent in a git worktree)")


def work(index: int = 1, *, deadline: float | None = None) -> EditorWorkItem:
    return EditorWorkItem(make_request(f"request-{index}"), deadline)


def assert_reaped(adapter: FixtureProcess) -> None:
    snapshot = adapter.snapshot()
    assert not snapshot.compute_child_alive and snapshot.compute_child_reaped
    assert snapshot.cleanup_verified and snapshot.healthy
    assert not snapshot.io_worker_alive
    assert snapshot.generations_reaped == snapshot.generation
    assert all(child.poll() is not None for child in adapter.children)


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
@pytest.mark.usefixtures("requires_project_venv")
def test_windows_editor_callsite_owns_venv_interpreter_and_descendant(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FixtureProcess(project_root)
    executable = project_root / ".venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(
        adapter, "_command", lambda _generation: [str(executable), "-c", _OWNED_DESCENDANT_PROGRAM]
    )
    job = None
    try:
        process = adapter._start()
        job = adapter._job
        assert isinstance(process, WindowsOwnedProcess) and job is not None
        assert process.stdout is not None
        line = bounded_readline(process.stdout, what="the owned interpreter's pid line")
        interpreter_pid, descendant_pid = map(int, line.split())
        assert {process.pid, interpreter_pid, descendant_pid} <= set(job.process_ids())
    finally:
        adapter._stop("closed", graceful=False)
    assert job is not None and job.process_ids() == ()
    assert_reaped(adapter)


def test_editor_windows_spawn_failure_never_falls_back_to_popen(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[bool] = []

    class FailedJob:
        def spawn_project_python(self, **kwargs: object) -> None:
            assert kwargs["cleanup_timeout_seconds"] == 0.73
            raise OSError("test-owned atomic launch failure")

        def close(self) -> None:
            closed.append(True)

    # The patched platform would otherwise look for a Windows venv layout on Linux.
    monkeypatch.setattr(process_module, "project_editor_python", lambda _root: Path(sys.executable))
    monkeypatch.setattr(process_module, "project_editor_environment", lambda _config: {})
    monkeypatch.setattr(process_module.sys, "platform", "win32")
    monkeypatch.setattr(process_module, "WindowsJob", FailedJob)
    monkeypatch.setattr(process_module, "_creation_flags", lambda: 0)
    monkeypatch.setattr(
        process_module.subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail("unowned Popen fallback"),
    )
    adapter = FixtureProcess(project_root)
    adapter.config = replace(adapter.config, kill_seconds=0.73)
    with pytest.raises(OSError, match="atomic launch failure"):
        adapter._start()
    assert closed == [True]
    assert adapter._process is None and adapter._job is None


@pytest.mark.usefixtures("requires_project_venv")
def test_transient_process_reaps_each_generation_and_recovers(project_root: Path) -> None:
    adapter = FixtureProcess(project_root)
    adapter.config = replace(
        adapter.config, request_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS
    )
    try:
        assert adapter.edit_batch((work(),))[0].reason_codes == ("fixture_result",)
        assert_reaped(adapter)
        adapter.edit_batch((work(2),))
        assert_reaped(adapter)
        assert adapter.snapshot().generation == 2
        assert adapter.children[0].pid != adapter.children[1].pid
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_a_persistent_child_serves_two_batches_then_exits_on_unload(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "persistent", persistent=True)
    adapter.config = replace(
        adapter.config, request_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS
    )
    try:
        assert adapter.residency_report() is None and not adapter.resident
        assert adapter.edit_batch((work(),))[0].reason_codes == ("fixture_result",)
        report = adapter.residency_report()
        assert report is not None and report.rss_bytes == 4096
        assert report.cuda_reserved_bytes is None
        assert adapter.resident
        first = adapter.children[0]
        assert first.poll() is None
        assert adapter.edit_batch((work(2),))[0].request_id == "request-2"
        assert len(adapter.children) == 1 and adapter.snapshot().generation == 1
    finally:
        adapter.unload()
    assert first.poll() is not None
    assert adapter.residency_report() is None and not adapter.resident
    assert_reaped(adapter)


@pytest.mark.usefixtures("requires_project_venv")
def test_a_resident_child_that_died_is_replaced_by_a_fresh_one(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "persistent", persistent=True)
    adapter.config = replace(
        adapter.config, request_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS
    )
    try:
        adapter.edit_batch((work(),))
        first = adapter.children[0]
        first.kill()
        first.wait(timeout=CI_CHILD_CLEANUP_SECONDS)
        assert not adapter.resident
        adapter.edit_batch((work(2),))
        assert len(adapter.children) == 2 and adapter.snapshot().generation == 2
        assert adapter.resident
    finally:
        adapter.unload()
    assert_reaped(adapter)


@pytest.mark.usefixtures("requires_project_venv")
def test_a_persistent_child_that_sends_no_report_is_not_kept(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "persistent_no_report", persistent=True)
    adapter.config = replace(adapter.config, request_timeout_seconds=2.0)
    try:
        with pytest.raises((LocalEditorError, EditorWorkerProtocolError, ServiceDeadlineError)):
            adapter.edit_batch((work(),))
        assert not adapter.resident and adapter.residency_report() is None
    finally:
        adapter.unload()
    assert_reaped(adapter)


def test_persistent_flux_process_refuses_other_operations_before_spawn(project_tmp: Path) -> None:
    base = FixtureProcess(project_tmp).config
    with pytest.raises(ValueError, match="strict boolean"):
        replace(base, persistent=1)  # type: ignore[arg-type]
    backend = replace(flux_backend_config(project_tmp), max_output_bytes=base.max_output_bytes)
    config = replace(base, backend=backend, persistent=True)
    with pytest.raises(ValueError, match="CUDA FLUX native-mask edit"):
        replace(config, reference_generation=ReferenceGenerationLimits(1, 1))

    adapter = EditorProcessAdapter(config)
    request = make_request(active_capabilities=flux_capabilities())
    non_native = request.model_copy(update={"selected_mask_transport": MaskTransport.NONE})
    with pytest.raises(LocalEditorError, match="requires native-mask edit") as caught:
        adapter.edit_batch((EditorWorkItem(non_native),))
    assert caught.value.code == "unsupported"
    assert not adapter.resident and adapter.startups_total == 0


def test_the_one_shot_adapter_is_never_resident(project_root: Path) -> None:
    adapter = FixtureProcess(project_root)
    assert adapter.releases_memory_by_process_exit is True
    assert not adapter.resident and adapter.residency_report() is None


def test_process_config_reserves_entire_base64_result_batch(project_root: Path) -> None:
    output_bound = 100_000
    batch_size = 2
    required = minimum_result_frame_bytes(
        max_output_bytes=output_bound,
        max_batch_size=batch_size,
    )
    values = {
        "project_root": project_root,
        "backend": backend_config(project_root, max_output_bytes=output_bound),
        "max_image_bytes": 1_000_000,
        "max_request_body_bytes": 2_000_000,
        "max_output_bytes": output_bound,
        "max_batch_size": batch_size,
        "startup_timeout_seconds": 5.0,
        "request_timeout_seconds": 1.0,
        "memory_poll_seconds": 0.2,
        "shutdown_seconds": 0.1,
        "kill_seconds": 0.5,
        "cpu_threads": 1,
    }

    accepted = EditorProcessConfig(max_frame_bytes=required, **values)  # type: ignore[arg-type]
    assert accepted.max_frame_bytes == required
    with pytest.raises(ValueError, match="result batch"):
        EditorProcessConfig(max_frame_bytes=required - 1, **values)  # type: ignore[arg-type]


def test_flux_process_launch_serializes_backend_identity_and_all_local_paths(
    project_tmp: Path,
) -> None:
    root = project_tmp / "flux-process"
    executable = (
        root / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    )
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    (root / ".venv" / "pyvenv.cfg").write_text(
        "include-system-site-packages = false\n", encoding="utf-8"
    )
    backend = flux_backend_config(root)
    adapter = EditorProcessAdapter(
        EditorProcessConfig(
            project_root=root,
            backend=backend,
            max_image_bytes=1_000_000,
            max_request_body_bytes=2_000_000,
            max_frame_bytes=4_194_304,
            max_output_bytes=1_000_000,
            max_batch_size=2,
            startup_timeout_seconds=5.0,
            request_timeout_seconds=5.0,
            shutdown_seconds=0.1,
            kill_seconds=0.5,
            memory_poll_seconds=0.2,
            cpu_threads=1,
            max_process_rss_bytes=8 << 30,
        )
    )

    command = adapter._command(1)
    launch = json.loads(command[-1])

    assert adapter.backend_id == "flux2_klein_native_mask"
    assert launch["backend_id"] == "flux2_klein_native_mask"
    assert launch["backend"]["transformer_gguf_path"].endswith("flux.gguf")
    assert launch["backend"]["text_encoder_gguf_path"].endswith("qwen.gguf")
    assert launch["max_process_rss_bytes"] == 8 << 30


def test_process_ram_budget_is_explicit_and_bounded(project_root: Path) -> None:
    values = {
        "project_root": project_root,
        "backend": backend_config(project_root, max_output_bytes=100_000),
        "max_image_bytes": 1_000_000,
        "max_request_body_bytes": 2_000_000,
        "max_frame_bytes": 1_048_576,
        "max_output_bytes": 100_000,
        "max_batch_size": 2,
        "startup_timeout_seconds": 5.0,
        "request_timeout_seconds": 5.0,
        "memory_poll_seconds": 0.2,
        "shutdown_seconds": 0.1,
        "kill_seconds": 0.5,
        "cpu_threads": 1,
    }

    assert EditorProcessConfig(**values, max_process_rss_bytes=8 << 30).max_process_rss_bytes
    # Decision 315: no source ceiling; a host with more RAM than the former 512 GiB cap is valid.
    assert EditorProcessConfig(**values, max_process_rss_bytes=1024 << 30).max_process_rss_bytes
    for invalid in (True, (1 << 30) - 1):
        with pytest.raises(ValueError, match="RAM budget"):
            EditorProcessConfig(**values, max_process_rss_bytes=invalid)  # type: ignore[arg-type]
    for threads in (0, True):
        with pytest.raises(ValueError, match="positive"):
            EditorProcessConfig(**{**values, "cpu_threads": threads})  # type: ignore[arg-type]
    assert EditorProcessConfig(**{**values, "cpu_threads": 512}).cpu_threads == 512


def test_process_ram_watchdog_enforces_the_configured_tree_limit(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit = 8 << 30
    config = EditorProcessConfig(
        project_root=project_root,
        backend=backend_config(project_root, max_output_bytes=100_000),
        max_image_bytes=1_000_000,
        max_request_body_bytes=2_000_000,
        max_frame_bytes=1_048_576,
        max_output_bytes=100_000,
        max_batch_size=2,
        startup_timeout_seconds=5.0,
        request_timeout_seconds=5.0,
        shutdown_seconds=0.1,
        kill_seconds=0.5,
        memory_poll_seconds=0.2,
        cpu_threads=1,
        max_process_rss_bytes=limit,
    )
    adapter = EditorProcessAdapter(config)
    monkeypatch.setattr(adapter, "_owned_process_ids", lambda: (101, 202))
    monkeypatch.setattr(process_module, "_process_tree_rss_bytes", lambda _: limit + 1)

    with pytest.raises(LocalEditorError, match="RAM budget") as caught:
        adapter._enforce_process_memory()
    assert caught.value.code == "resource_limited"

    monkeypatch.setattr(process_module, "_process_tree_rss_bytes", lambda _: limit - 1)
    assert adapter._enforce_process_memory() == limit - 1


def test_process_rejects_batch_above_trusted_capacity_without_starting_child(
    project_root: Path,
) -> None:
    adapter = FixtureProcess(project_root)

    with pytest.raises(EditorWorkerProtocolError, match="batch size"):
        adapter.edit_batch((work(1), work(2), work(3)))

    assert not adapter.children


@pytest.mark.parametrize(
    ("mode", "exception"),
    [
        ("crash", EditorWorkerProtocolError),
        ("malformed", EditorWorkerProtocolError),
        ("oom", LocalEditorError),
        ("hang", ServiceDeadlineError),
    ],
)
@pytest.mark.usefixtures("requires_project_venv")
def test_crash_corrupt_oom_and_hang_are_reaped_then_recover(
    project_root: Path, mode: str, exception: type[BaseException]
) -> None:
    adapter = FixtureProcess(project_root, mode)
    if mode == "hang":
        adapter.config = replace(adapter.config, request_timeout_seconds=0.5)
    try:
        with pytest.raises(exception):
            adapter.edit_batch((work(),))
        assert_reaped(adapter)
        if mode == "hang":
            assert adapter.snapshot().termination_escalated
        adapter.mode = "normal"
        adapter.edit_batch((work(2),))
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_startup_budget_expiry_is_startup_timed_out_and_child_is_reaped(
    project_root: Path,
) -> None:
    adapter = FixtureProcess(project_root, "hang_startup")
    adapter.config = replace(adapter.config, startup_timeout_seconds=0.6)
    try:
        with pytest.raises(WorkerStartupTimeoutError) as raised:
            adapter.edit_batch((work(),))
        assert raised.value.code == "startup_timed_out"
        snapshot = adapter.snapshot()
        assert snapshot.exit_reason == "startup_timed_out"
        assert snapshot.termination_escalated
        assert snapshot.last_startup_seconds is None and snapshot.last_inference_seconds is None
        assert_reaped(adapter)
        adapter.mode = "normal"
        adapter.config = replace(
            adapter.config, startup_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS
        )
        adapter.edit_batch((work(2),))
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_ram_watchdog_during_startup_is_resource_limited_and_child_is_reaped(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FixtureProcess(project_root, "hang_startup")
    adapter.config = replace(
        adapter.config, startup_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS
    )
    checks: list[bool] = []

    def exceed_budget() -> int:
        checks.append(True)
        raise LocalEditorError("resource_limited", "test-owned RAM budget breach")

    monkeypatch.setattr(adapter, "_enforce_process_memory", exceed_budget)
    try:
        with pytest.raises(LocalEditorError) as raised:
            adapter.edit_batch((work(),))
        assert raised.value.code == "resource_limited"
        assert not isinstance(raised.value, WorkerStartupTimeoutError)
        # The fixture never sends a readiness frame, so the watchdog fires in startup.
        assert checks
        snapshot = adapter.snapshot()
        assert snapshot.exit_reason == "resource_limited"
        assert snapshot.last_startup_seconds is None
        # A child that never became ready is not a load (cold-start evidence, S6).
        assert adapter.startups_total == 0
        assert_reaped(adapter)
    finally:
        monkeypatch.undo()
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_inference_budget_after_ready_is_deadline_exceeded(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "hang")
    adapter.config = replace(adapter.config, request_timeout_seconds=0.5)
    try:
        with pytest.raises(ServiceDeadlineError) as raised:
            adapter.edit_batch((work(),))
        assert not isinstance(raised.value, WorkerStartupTimeoutError)
        snapshot = adapter.snapshot()
        assert snapshot.exit_reason == "deadline_exceeded"
        assert snapshot.last_startup_seconds is not None
        assert snapshot.last_inference_seconds is None
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_caller_deadline_during_startup_is_deadline_exceeded(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "hang_startup")
    try:
        with pytest.raises(ServiceDeadlineError) as raised:
            adapter.edit_batch((work(deadline=time.monotonic() + 0.5),))
        assert not isinstance(raised.value, WorkerStartupTimeoutError)
        assert adapter.snapshot().exit_reason == "deadline_exceeded"
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_result_without_ready_frame_is_a_protocol_error(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "result_without_ready")
    try:
        with pytest.raises(EditorWorkerProtocolError, match="readiness"):
            adapter.edit_batch((work(),))
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_progress_before_ready_is_a_protocol_error(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "progress_before_ready")
    try:
        with pytest.raises(EditorWorkerProtocolError, match="readiness"):
            adapter.edit_batch((work(),))
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_progress_frames_drive_live_step_telemetry(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "progress")
    assert adapter.step_telemetry().phase == "idle"
    try:
        assert adapter.edit_batch((work(),))[0].reason_codes == ("fixture_result",)
        telemetry = adapter.step_telemetry()
        assert telemetry.generation == adapter.snapshot().generation == 1
        assert telemetry.phase == "idle" and telemetry.completed
        assert (telemetry.steps_completed, telemetry.call_step, telemetry.total_steps) == (3, 3, 3)
        assert telemetry.startup_seconds is not None and telemetry.startup_seconds > 0
        assert telemetry.first_step_seconds is not None and telemetry.first_step_seconds > 0
        assert telemetry.max_step_seconds is not None and telemetry.max_step_seconds > 0
        assert telemetry.mean_step_seconds is not None
        assert telemetry.tail_seconds is not None and telemetry.tail_seconds >= 0
        assert_reaped(adapter)
    finally:
        adapter.unload()


@pytest.mark.usefixtures("requires_project_venv")
def test_editor_completed_batch_records_startup_and_inference_durations(
    project_root: Path,
) -> None:
    adapter = FixtureProcess(project_root)
    assert adapter.end_to_end_timeout_seconds == CI_NORMAL_CHILD_DEADLINE_SECONDS + 5.0
    try:
        adapter.edit_batch((work(),))
        snapshot = adapter.snapshot()
        assert snapshot.last_startup_seconds is not None and snapshot.last_startup_seconds > 0
        assert snapshot.last_inference_seconds is not None
        assert snapshot.last_inference_seconds >= 0
        assert adapter.startups_total == 1
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_editor_process_config_rejects_invalid_startup_budget(project_root: Path) -> None:
    config = FixtureProcess(project_root).config
    for invalid in (0.0, -1.0, float("inf"), float("nan"), True):
        with pytest.raises(ValueError, match="time limits"):
            replace(config, startup_timeout_seconds=invalid)
    # Decision 315: a deadline above the former one-hour source ceiling is the profile's choice.
    assert replace(config, startup_timeout_seconds=7_200.0).startup_timeout_seconds == 7_200.0


@pytest.fixture
def synthetic_project_root(project_tmp: Path) -> Path:
    directory_name = "Scripts" if sys.platform == "win32" else "bin"
    executable_name = "python.exe" if sys.platform == "win32" else "python"
    executable = project_tmp / ".venv" / directory_name / executable_name
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_bytes(b"test-only executable marker")
    (project_tmp / ".venv" / "pyvenv.cfg").write_text(
        "include-system-site-packages = false\n", encoding="utf-8"
    )
    return project_tmp


def test_worker_environment_is_offline_project_local_and_credential_free(
    synthetic_project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = synthetic_project_root
    monkeypatch.setenv("HF_TOKEN", "dummy-test-token")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-test-key")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "3")
    monkeypatch.setenv("CUDA_DEVICE_ORDER", "FASTEST_FIRST")
    adapter = FixtureProcess(project_root)

    with pytest.raises(ResourceAdmissionError, match="visibility remapping"):
        project_editor_environment(adapter.config)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES")
    with pytest.raises(ResourceAdmissionError, match="PCI_BUS_ID"):
        project_editor_environment(adapter.config)
    monkeypatch.setenv("CUDA_DEVICE_ORDER", "PCI_BUS_ID")
    cache_root = project_root / ".cache" / "r1-editor-process"
    temp_root = project_root / ".tmp" / "r1-editor-process"
    monkeypatch.setenv("IMAGE_CORRECTION_MANAGED_CACHE_ROOT", str(cache_root))
    monkeypatch.setenv("IMAGE_CORRECTION_MANAGED_TEMP_ROOT", str(temp_root))
    environment = project_editor_environment(adapter.config)

    assert "HF_TOKEN" not in environment and "GEMINI_API_KEY" not in environment
    assert environment["HF_HUB_OFFLINE"] == "1"
    assert environment["DIFFUSERS_OFFLINE"] == "1"
    assert Path(environment["HF_HOME"]).is_relative_to(cache_root)
    assert Path(environment["TEMP"]).is_relative_to(temp_root)
    assert "CUDA_VISIBLE_DEVICES" not in environment
    assert environment["CUDA_DEVICE_ORDER"] == "PCI_BUS_ID"
    if sys.platform == "win32":
        assert environment.get("PROGRAMFILES") == os.environ.get("PROGRAMFILES")
    assert all(
        Path(value).is_relative_to(project_root)
        for name, value in environment.items()
        if name
        in {
            "TEMP",
            "TMP",
            "TMPDIR",
            "HF_HOME",
            "TORCH_HOME",
            "CUDA_CACHE_PATH",
            "USERPROFILE",
        }
    )


def test_expired_work_never_starts_process(project_root: Path) -> None:
    adapter = FixtureProcess(project_root)
    with pytest.raises(ServiceDeadlineError):
        adapter.edit_batch((work(deadline=time.monotonic() - 1),))
    assert adapter.snapshot().generation == 0
    assert not adapter.children


def test_sdxl_adapter_rejects_out_of_envelope_geometry_before_any_child(
    project_root: Path,
) -> None:
    adapter = FixtureProcess(project_root)
    oversized = make_request(
        "request-oversized",
        source_bytes=png(40, 30, color=(1, 2, 3)),
        mask_bytes=png(40, 30, color=255),
    )

    with pytest.raises(LocalEditorError) as rejected:
        adapter.compatibility_key(oversized)
    with pytest.raises(LocalEditorError) as batch_rejected:
        adapter.edit_batch((EditorWorkItem(oversized),))

    assert rejected.value.code == "invalid_image"
    assert batch_rejected.value.code == "invalid_image"
    assert adapter.snapshot().generation == 0
    assert not adapter.children


def test_flux_adapter_admission_uses_the_backend_validator_without_loading(
    project_tmp: Path,
) -> None:
    root = project_tmp / "flux-admission"
    adapter = EditorProcessAdapter(
        EditorProcessConfig(
            project_root=root,
            backend=flux_backend_config(root),
            max_image_bytes=1_000_000,
            max_request_body_bytes=2_000_000,
            max_frame_bytes=4_194_304,
            max_output_bytes=1_000_000,
            max_batch_size=2,
            startup_timeout_seconds=5.0,
            request_timeout_seconds=5.0,
            shutdown_seconds=0.1,
            kill_seconds=0.5,
            memory_poll_seconds=0.2,
            cpu_threads=1,
        )
    )
    accepted = make_request(
        "flux-accepted",
        active_capabilities=flux_capabilities(),
        source_bytes=png(64, 48, color=(1, 2, 3)),
        mask_bytes=png(64, 48, color=255),
    )
    # 80x48 exceeds the fixture source_max_side of 64 while staying 16-aligned.
    oversized = make_request(
        "flux-oversized",
        active_capabilities=flux_capabilities(),
        source_bytes=png(80, 48, color=(1, 2, 3)),
        mask_bytes=png(80, 48, color=255),
    )
    foreign = make_request("flux-foreign")

    key = adapter.compatibility_key(accepted)
    with pytest.raises(LocalEditorError) as geometry:
        adapter.compatibility_key(oversized)
    with pytest.raises(LocalEditorError) as capability:
        adapter.compatibility_key(foreign)

    assert (key.width, key.height) == (64, 48)
    assert geometry.value.code == "invalid_image"
    assert capability.value.code == "unsupported"
    assert not adapter.loaded
    assert adapter.snapshot().generation == 0


@pytest.mark.usefixtures("requires_project_venv")
def test_huge_finite_poll_and_deadlines_reach_the_platform_wait_capped(project_root: Path) -> None:
    """``Event.wait`` raises OverflowError past the platform limit: the watchdog wait is capped."""

    adapter = FixtureProcess(project_root)
    adapter.config = replace(
        adapter.config,
        memory_poll_seconds=1e300,
        startup_timeout_seconds=1e300,
        request_timeout_seconds=1e300,
    )
    try:
        results = adapter.edit_batch((work(deadline=time.monotonic() + 1e300),))
        assert results[0].reason_codes == ("fixture_result",)
        assert_reaped(adapter)
    finally:
        adapter.unload()


# --- DIAG-1226: the worker start timeline of an owned editor log -----------------------


@contextlib.contextmanager
def timeline() -> Iterator[list[dict[str, str]]]:
    """Collect timeline records the way the owned log receives them."""

    records: list[dict[str, str]] = []

    def keep(kind: str, body: str) -> None:
        assert kind == "editor_timeline"
        records.append(dict(item.split("=", 1) for item in body.split(" ")))

    with record_sink(keep):
        yield records


def _events(records: list[dict[str, str]]) -> list[str]:
    stamps = [int(item["monotonic_ms"]) for item in records]
    assert stamps == sorted(stamps)
    return [item["event"] for item in records]


@pytest.mark.usefixtures("requires_project_venv")
def test_timeline_records_a_cold_start_and_the_exit(project_root: Path) -> None:
    adapter = FixtureProcess(project_root)
    with timeline() as records:
        try:
            adapter.edit_batch((work(),))
        finally:
            adapter.unload()

    assert _events(records) == ["spawn_started", "spawned", "ready", "exited"]
    assert [item.get("cold") for item in records] == ["1", "1", "1", None]
    assert {item["generation"] for item in records} == {"1"}
    assert records[-1]["exit_code"] == "0"


@pytest.mark.usefixtures("requires_project_venv")
def test_a_child_that_exits_slowly_after_its_result_keeps_its_own_exit_code(
    project_root: Path,
) -> None:
    adapter = FixtureProcess(project_root, "slow_exit")
    with timeline() as records:
        try:
            adapter.edit_batch((work(),))
        finally:
            adapter.unload()

    assert records[-1]["exit_code"] == "0"


@pytest.mark.usefixtures("requires_project_venv")
def test_a_child_still_running_after_the_grace_period_is_terminated(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "linger")
    adapter.config = replace(adapter.config, shutdown_seconds=0.1)
    with timeline() as records:
        try:
            results = adapter.edit_batch((work(),))
        finally:
            adapter.unload()

    assert results[0].reason_codes == ("fixture_result",)
    assert records[-1]["exit_code"] != "0"
    assert_reaped(adapter)


@pytest.mark.usefixtures("requires_project_venv")
def test_a_stalled_ready_record_does_not_hold_back_readiness(project_root: Path) -> None:
    adapter = FixtureProcess(project_root)
    started_during_write: list[bool] = []

    def stall(_kind: str, body: str) -> None:
        if "event=ready " not in body:
            return
        # The write lasts until the start is counted; only a signalled start gets that far.
        limit = time.monotonic() + CI_NORMAL_CHILD_DEADLINE_SECONDS / 2
        while adapter._startups_total == 0 and time.monotonic() < limit:
            time.sleep(0.01)
        started_during_write.append(adapter._startups_total == 1)

    with record_sink(stall):
        try:
            adapter.edit_batch((work(),))
        finally:
            adapter.unload()

    assert started_during_write == [True]


@pytest.mark.usefixtures("requires_project_venv")
@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("hang_startup", ["spawn_started", "spawned", "startup_timed_out", "exited"]),
        ("hang", ["spawn_started", "spawned", "ready", "batch_deadline_exceeded", "exited"]),
        ("crash", ["spawn_started", "spawned", "ready", "exited"]),
    ],
)
def test_timeline_records_a_timeout_or_a_crash_with_the_exit_code(
    project_root: Path, mode: str, expected: list[str]
) -> None:
    adapter = FixtureProcess(project_root, mode)
    if mode == "hang_startup":
        adapter.config = replace(adapter.config, startup_timeout_seconds=0.6)
    if mode == "hang":
        adapter.config = replace(adapter.config, request_timeout_seconds=0.5)
    with timeline() as records:
        try:
            with pytest.raises((ServiceDeadlineError, EditorWorkerProtocolError, LocalEditorError)):
                adapter.edit_batch((work(),))
        finally:
            adapter.unload()

    events = _events(records)
    # A crash may come before or after the ready frame; the exit code is what names it.
    assert events == expected or (mode == "crash" and events == [*expected[:2], "exited"])
    assert records[-1]["exit_code"] != "0"
    if mode == "hang_startup":
        # The startup budget starts just before ``spawn_started`` on Linux and after ``spawned``
        # on Windows. Measuring from ``spawn_started`` keeps the process launch out of the gap
        # on Linux; the 100 ms below the 0.6 s budget covers the Linux setup ahead of it.
        assert int(records[2]["monotonic_ms"]) - int(records[0]["monotonic_ms"]) >= 500


@pytest.mark.usefixtures("requires_project_venv")
def test_timeline_records_a_caller_deadline_during_startup(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "hang_startup")
    with timeline() as records:
        try:
            with pytest.raises(ServiceDeadlineError):
                adapter.edit_batch((work(deadline=time.monotonic() + 0.5),))
        finally:
            adapter.unload()

    assert _events(records) == ["spawn_started", "spawned", "startup_deadline_exceeded", "exited"]


@pytest.mark.usefixtures("requires_project_venv")
def test_timeline_records_a_refused_spawn(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FixtureProcess(project_root)

    def refuse(_generation: int) -> list[str]:
        raise OSError("private path words")

    monkeypatch.setattr(adapter, "_command", refuse)
    with timeline() as records:
        try:
            with pytest.raises(OSError, match="private path"):
                adapter.edit_batch((work(),))
        finally:
            monkeypatch.undo()
            adapter.unload()

    assert _events(records) == ["spawn_started", "spawn_failed"]
    assert "private" not in str(records)


@pytest.mark.usefixtures("requires_project_venv")
def test_timeline_marks_a_reused_child_as_not_cold(project_root: Path) -> None:
    adapter = FixtureProcess(project_root, "persistent", persistent=True)
    adapter.config = replace(
        adapter.config, request_timeout_seconds=CI_NORMAL_CHILD_DEADLINE_SECONDS
    )
    with timeline() as records:
        try:
            adapter.edit_batch((work(),))
            adapter.edit_batch((work(2),))
        finally:
            adapter.unload()

    assert _events(records) == ["spawn_started", "spawned", "ready", "reused", "ready", "exited"]
    assert [item.get("cold") for item in records] == ["1", "1", "1", "0", "0", None]
