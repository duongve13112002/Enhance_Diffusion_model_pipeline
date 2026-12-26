"""Real CPU child processes prove memory ownership, fatal failures and reaping."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from PIL import Image

import image_correction
import image_correction.sam3_process as process_module
import image_correction.sam3_smoke as smoke_module
from image_correction.concurrency import ServiceDeadlineError, WorkerStartupTimeoutError
from image_correction.sam3_adapter import Sam3AdapterConfig, Sam3AdapterError
from image_correction.sam3_contracts import SamProvenance, SamQuery, SamRequest, SamWorkItem
from image_correction.sam3_process import (
    Sam3ProcessAdapter,
    Sam3ProcessConfig,
    project_python,
    project_worker_environment,
    worker_package_root,
)
from image_correction.sam3_process_ownership import WindowsOwnedProcess
from image_correction.sam3_service import Sam3ManagedService, Sam3ServiceConfig, create_sam3_app
from image_correction.sam3_worker_protocol import (
    WorkerProtocolError,
    batch_payload,
    encode_frame,
    envelope,
    parse_batch,
    parse_responses,
    read_frame,
    write_frame,
)
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from tests.support.bounded_io import bounded_readline
from tests.support.project_venv import build_project_venv_root

CI_CHILD_DEADLINE_SECONDS = 8.0
# Graceful-exit wait for a test that asserts the child's own exit code. A child still running when
# it ends is terminated (exit code 1 on Windows); a loaded host exceeds the fixture's 0.1 s.
CI_CHILD_CLEANUP_SECONDS = 3.0

_OWNED_DESCENDANT_PROGRAM = (
    "import os, subprocess, sys; "
    "child=subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], "
    "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
    "print(os.getpid(), child.pid, flush=True); child.wait()"
)


@pytest.fixture
def venv_root(project_tmp: Path) -> Path:
    """A test-owned root: the supervisor only launches ``<root>/.venv``, which a worktree lacks."""

    return build_project_venv_root(
        project_tmp, fixture_scripts=("tests/fixtures/sam3_worker_fixture.py",)
    )


def item(index: int = 1, timeout: float = 2.0) -> SamWorkItem:
    data = b"explicit-test-fixture"
    return SamWorkItem(
        request=SamRequest(
            request_id=f"request-{index}",
            image_id=f"image-{index}",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=1,
            image_height=1,
            queries=(
                SamQuery(
                    query_id="query",
                    text="cup",
                    max_candidates=32,
                ),
            ),
            timeout_seconds=timeout,
        ),
        image_bytes=data,
    )


class FixtureAdapter(Sam3ProcessAdapter):
    def __init__(self, root: Path, mode: str = "normal", persistent: bool = False) -> None:
        super().__init__(
            Sam3ProcessConfig(
                project_root=root,
                adapter=Sam3AdapterConfig(
                    allow_tf32=False,
                    instance_threshold=0.5,
                    mask_threshold=0.5,
                    max_response_bytes=128 * 1024 * 1024,
                    snapshot_path=root / "models/sam3",
                    device="cpu",
                    dtype="float32",
                    attention_backend="sdpa",
                    ram_budget_bytes=4 << 30,
                ),
                max_image_bytes=1024 * 1024,
                max_frame_bytes=1024 * 1024,
                max_response_bytes=1024 * 1024,
                startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
                request_timeout_seconds=2.0,
                shutdown_seconds=0.1,
                kill_seconds=0.5,
                cpu_threads=1,
                persistent=persistent,
            )
        )
        self.mode = mode
        self.children: list[subprocess.Popen[bytes] | WindowsOwnedProcess] = []

    def _command(self, generation: int) -> list[str]:
        return [
            str(
                self.config.project_root
                / ".venv"
                / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            ),
            str(self.config.project_root / "tests/fixtures/sam3_worker_fixture.py"),
            "--mode",
            self.mode,
            "--generation",
            str(generation),
            "--parent-pid",
            str(os.getpid()),
        ]

    def _start(self) -> subprocess.Popen[bytes] | WindowsOwnedProcess:
        process = super()._start()
        self.children.append(process)
        return process


def assert_reaped(adapter: FixtureAdapter) -> None:
    snapshot = adapter.snapshot()
    assert not snapshot.compute_child_alive
    assert snapshot.compute_child_exited and snapshot.compute_child_reaped
    assert snapshot.cleanup_verified and snapshot.healthy
    assert not snapshot.io_worker_alive
    assert adapter._process is None
    assert all(process.poll() is not None for process in adapter.children)
    assert all(process.stdin is not None and process.stdin.closed for process in adapter.children)
    assert all(process.stdout is not None and process.stdout.closed for process in adapter.children)


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
def test_windows_sam_callsite_owns_venv_interpreter_and_descendant(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FixtureAdapter(venv_root)
    executable = project_python(venv_root)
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


def test_sam_windows_spawn_failure_never_falls_back_to_popen(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[bool] = []

    class FailedJob:
        def spawn_project_python(self, **kwargs: object) -> None:
            assert kwargs["cleanup_timeout_seconds"] == 0.73
            raise OSError("test-owned atomic launch failure")

        def close(self) -> None:
            closed.append(True)

    # The patched platform would otherwise look for a Windows venv layout on Linux.
    monkeypatch.setattr(process_module, "project_python", lambda _root: Path(sys.executable))
    monkeypatch.setattr(process_module.sys, "platform", "win32")
    monkeypatch.setattr(process_module, "WindowsJob", FailedJob)
    monkeypatch.setattr(process_module, "_worker_creation_flags", lambda: 0)
    monkeypatch.setattr(
        process_module.subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail("unowned Popen fallback"),
    )
    adapter = FixtureAdapter(venv_root)
    adapter.config = replace(adapter.config, kill_seconds=0.73)
    with pytest.raises(OSError, match="atomic launch failure"):
        adapter._start()
    assert closed == [True]
    assert adapter._process is None and adapter._job is None


def test_transient_child_releases_allocation_and_next_batch_starts_clean_generation(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root)
    adapter.config = replace(
        adapter.config,
        request_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
        shutdown_seconds=CI_CHILD_CLEANUP_SECONDS,
    )
    try:
        assert (
            adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))[0].request_id
            == "request-1"
        )
        assert_reaped(adapter)
        assert adapter.snapshot().generation == 1
        assert adapter.snapshot().exit_code == 0
        adapter.process_batch((item(2, timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert_reaped(adapter)
        assert adapter.snapshot().generation == 2
        assert adapter.children[0].pid != adapter.children[1].pid
    finally:
        adapter.unload()


@pytest.mark.parametrize(
    "mode,exception",
    [
        ("crash", WorkerProtocolError),
        ("malformed", WorkerProtocolError),
        ("trailing", WorkerProtocolError),
        ("oom", Sam3AdapterError),
        ("hang", ServiceDeadlineError),
    ],
)
def test_fatal_generation_is_reaped_and_next_generation_recovers(
    venv_root: Path, mode: str, exception: type[Exception]
) -> None:
    adapter = FixtureAdapter(venv_root, mode)
    adapter.config = replace(adapter.config, request_timeout_seconds=CI_CHILD_DEADLINE_SECONDS)
    started = time.monotonic()
    try:
        request_timeout = 0.8 if mode == "hang" else CI_CHILD_DEADLINE_SECONDS
        with pytest.raises(exception) as raised:
            adapter.process_batch((item(timeout=request_timeout),))
        assert time.monotonic() - started < request_timeout + 2
        assert_reaped(adapter)
        if mode == "oom":
            assert adapter.snapshot().exit_reason == "out_of_memory"
            # The child's failure diagnostic reaches the parent for the operator log.
            assert getattr(raised.value, "diagnostic", None) == "Sam3AdapterError:out_of_memory"
        if mode == "hang":
            assert adapter.snapshot().termination_escalated
        adapter.mode = "normal"
        adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_startup_budget_expiry_is_startup_timed_out_and_child_is_reaped(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "hang_startup")
    adapter.config = replace(
        adapter.config,
        startup_timeout_seconds=0.6,
        request_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
    )
    try:
        with pytest.raises(WorkerStartupTimeoutError) as raised:
            adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert raised.value.code == "startup_timed_out"
        snapshot = adapter.snapshot()
        assert snapshot.exit_reason == "startup_timed_out"
        assert snapshot.termination_escalated
        assert snapshot.last_startup_seconds is None and snapshot.last_inference_seconds is None
        # A worker that never became ready is not a load (cold-start evidence, S6).
        assert adapter.startups_total == 0
        assert_reaped(adapter)
        adapter.mode = "normal"
        adapter.config = replace(adapter.config, startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS)
        adapter.process_batch((item(2, timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert adapter.startups_total == 1
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_inference_budget_after_ready_is_deadline_exceeded_not_startup(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "hang")
    adapter.config = replace(
        adapter.config,
        startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
        request_timeout_seconds=0.5,
    )
    try:
        with pytest.raises(ServiceDeadlineError) as raised:
            adapter.process_batch((item(),))
        assert not isinstance(raised.value, WorkerStartupTimeoutError)
        snapshot = adapter.snapshot()
        assert snapshot.exit_reason == "deadline_exceeded"
        assert snapshot.last_startup_seconds is not None
        assert snapshot.last_inference_seconds is None
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_caller_deadline_during_startup_is_deadline_exceeded(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root, "hang_startup")
    adapter.config = replace(adapter.config, startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS)
    try:
        with pytest.raises(ServiceDeadlineError) as raised:
            adapter.process_batch((item(timeout=0.5),))
        assert not isinstance(raised.value, WorkerStartupTimeoutError)
        assert adapter.snapshot().exit_reason == "deadline_exceeded"
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_result_without_ready_frame_is_a_protocol_error(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root, "result_without_ready")
    adapter.config = replace(adapter.config, startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS)
    try:
        with pytest.raises(WorkerProtocolError, match="readiness"):
            adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_completed_batch_records_separate_startup_and_inference_durations(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root)
    adapter.config = replace(
        adapter.config,
        startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
        request_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
    )
    assert adapter.end_to_end_timeout_seconds == 2 * CI_CHILD_DEADLINE_SECONDS
    try:
        adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))
        snapshot = adapter.snapshot()
        assert snapshot.last_startup_seconds is not None and snapshot.last_startup_seconds > 0
        assert snapshot.last_inference_seconds is not None
        assert snapshot.last_inference_seconds >= 0
        assert adapter.startups_total == 1
        assert_reaped(adapter)
        # An unload and a second batch is a second load: the count is per ready worker.
        adapter.process_batch((item(2, timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert adapter.startups_total == 2
        assert_reaped(adapter)
    finally:
        adapter.unload()


def test_hung_unload_after_result_is_escalated_and_reaped(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root, "hang_after_response")
    try:
        adapter.process_batch((item(),))
        assert_reaped(adapter)
        assert adapter.snapshot().termination_escalated
    finally:
        adapter.unload()


def test_cleanup_failure_preserves_ownership_and_unhealthy_until_retry(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FixtureAdapter(venv_root, "hang_after_response")
    original_start = adapter._start
    original_wait = None

    def start() -> subprocess.Popen[bytes]:
        nonlocal original_wait
        process = original_start()
        original_wait = process.wait
        monkeypatch.setattr(
            process,
            "wait",
            lambda **_: (_ for _ in ()).throw(RuntimeError("synthetic wait failure")),
        )
        return process

    monkeypatch.setattr(adapter, "_start", start)
    try:
        with pytest.raises(Sam3AdapterError, match="cleanup is unverified"):
            adapter.process_batch((item(),))
        assert adapter._process is adapter.children[0]
        assert not adapter.snapshot().healthy
        assert not adapter.snapshot().cleanup_verified
        assert original_wait is not None
        monkeypatch.setattr(adapter.children[0], "wait", original_wait)
        adapter.unload()
        assert_reaped(adapter)
    finally:
        if original_wait is not None:
            monkeypatch.setattr(adapter.children[0], "wait", original_wait)
        adapter.unload()


def test_environment_is_offline_local_and_does_not_inherit_dummy_credentials(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HF_TOKEN", "dummy-test-owned")
    monkeypatch.setenv("OPENAI_API_KEY", "dummy-test-owned")
    cache_root = venv_root / ".cache" / "r1-sam3-process"
    temp_root = venv_root / ".tmp" / "r1-sam3-process"
    monkeypatch.setenv("IMAGE_CORRECTION_MANAGED_CACHE_ROOT", str(cache_root))
    monkeypatch.setenv("IMAGE_CORRECTION_MANAGED_TEMP_ROOT", str(temp_root))
    adapter = FixtureAdapter(venv_root)
    environment = project_worker_environment(adapter.config)
    assert "HF_TOKEN" not in environment and "OPENAI_API_KEY" not in environment
    assert environment["HF_HUB_OFFLINE"] == "1"
    assert environment["PYTHONPATH"] == str(worker_package_root())
    assert Path(environment["HF_HOME"]).is_relative_to(cache_root)
    assert Path(environment["TEMP"]).is_relative_to(temp_root)


def test_service_short_deadline_cannot_kill_valid_sibling_and_drain_is_reaped(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "slow")
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1024,
            max_request_body_bytes=4096,
            max_queries_per_request=2,
            max_query_bytes=64,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.05,
            # The valid sibling and the restart need a worker spawn, which a loaded Windows CI
            # runner can take more than 2 s to do; the short request (0.15 s) still expires.
            request_deadline_seconds=10.0,
            worker_startup_timeout_seconds=10.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: adapter,
    )
    outcomes: list[str] = []
    barrier = threading.Barrier(3)

    def submit(index: int, timeout: float) -> None:
        barrier.wait(timeout=2)
        try:
            outcomes.append(service.segment(item(index, timeout)).request_id)
        except ServiceDeadlineError:
            outcomes.append("expired")

    callers = [
        threading.Thread(target=submit, args=(1, 0.15)),
        threading.Thread(target=submit, args=(2, 10.0)),
    ]
    try:
        for caller in callers:
            caller.start()
        barrier.wait(timeout=2)
        for caller in callers:
            caller.join(timeout=12)
            assert not caller.is_alive()
        assert sorted(outcomes) == ["expired", "request-2"]
        assert service.snapshot().max_batch_size == 2
        assert service._scheduler.wait_until_idle(1)
        assert service.lifecycle_snapshot()["cleanup_verified"] is True
        assert service.snapshot().worker_count == 0
        assert_reaped(adapter)
        service.segment(item(3, 10.0))
        assert adapter.snapshot().generation == 2
    finally:
        service.close()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00\x00\x00\x10{}",
        b"\xff\xff\xff\xff",
        b"\x00\x00\x00\x02[]",
        b'\x00\x00\x00\x0d{"a":1,"a":2}',
        b'\x00\x00\x00\x09{"a":NaN}',
    ],
)
def test_protocol_rejects_partial_oversized_duplicate_nonfinite_and_nonobject(data: bytes) -> None:
    with pytest.raises(WorkerProtocolError):
        read_frame(io.BytesIO(data), 1024)


def test_protocol_rejects_duplicate_ids_unknown_paths_and_image_mismatch() -> None:
    with pytest.raises(WorkerProtocolError):
        batch_payload((item(), item()), 1)
    payload = batch_payload((item(),), 1)
    assert "deadline_monotonic" not in repr(payload)
    payload["items"][0]["path"] = "/untrusted"
    with pytest.raises(WorkerProtocolError):
        parse_batch(payload, 1, 1024)
    payload = batch_payload((item(),), 1)
    payload["items"][0]["request"]["image_sha256"] = "0" * 64
    with pytest.raises(WorkerProtocolError):
        parse_batch(payload, 1, 1024)
    with pytest.raises(WorkerProtocolError):
        encode_frame(envelope(1, "run", value=float("nan")), 1024)
    with pytest.raises(WorkerProtocolError):
        encode_frame(envelope(1, "run"), 2)


def test_internal_deadline_is_finite_bounded_and_expired_batch_never_starts(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root)
    for value in (float("inf"), float("nan"), time.monotonic() + 50):
        with pytest.raises(ValueError):
            adapter.process_batch((replace(item(), deadline_monotonic=value),))
    with pytest.raises(ServiceDeadlineError):
        adapter.process_batch((replace(item(), deadline_monotonic=time.monotonic() - 1),))
    assert adapter.snapshot().generation == 0


def test_close_prevents_launch_after_slot_admission_race(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root)
    entered = threading.Event()
    release = threading.Event()
    original_process = adapter.process_batch
    failures: list[BaseException] = []

    def paused(items: tuple[SamWorkItem, ...]) -> tuple:
        entered.set()
        assert release.wait(timeout=2)
        return original_process(items)

    adapter.process_batch = paused
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1024,
            max_request_body_bytes=4096,
            max_queries_per_request=2,
            max_query_bytes=64,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: adapter,
    )

    def submit() -> None:
        try:
            service.segment(item())
        except BaseException as error:
            failures.append(error)

    caller = threading.Thread(target=submit)
    caller.start()
    assert entered.wait(timeout=2)
    adapter.close()
    release.set()
    caller.join(timeout=2)
    service.close()
    assert not caller.is_alive()
    assert failures and isinstance(failures[0], Sam3AdapterError)
    assert adapter.snapshot().generation == 0
    assert service.snapshot().worker_count == 0


@pytest.mark.asyncio
async def test_a_real_worker_start_reaches_the_cold_start_block_of_the_real_app(
    venv_root: Path,
) -> None:
    """S6 (R-254/R-255): the first spawn of a lazily created worker is a measured cold start.

    The child is the CPU fixture worker, not a model: this proves the wiring from
    ``startups_total`` to ``signals.cold_start``, not a SAM 3 load time.
    """

    key = "TEST_ONLY_sam3_process_key"
    adapter = FixtureAdapter(venv_root)
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1024,
            max_request_body_bytes=4096,
            max_queries_per_request=2,
            max_query_bytes=64,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0,
            request_deadline_seconds=CI_CHILD_DEADLINE_SECONDS,
            worker_startup_timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: adapter,
        counts_worker_loads=True,
    )
    with io.BytesIO() as output:
        Image.new("RGB", (3, 2), "white").save(output, format="PNG")
        data = output.getvalue()
    metadata = SamRequest(
        request_id="request-1",
        image_id="image-1",
        image_sha256=hashlib.sha256(data).hexdigest(),
        image_width=3,
        image_height=2,
        queries=(
            SamQuery(
                query_id="query",
                text="cup",
                max_candidates=32,
            ),
        ),
        timeout_seconds=CI_CHILD_DEADLINE_SECONDS,
    )
    app = create_sam3_app(
        service,
        provenance=SamProvenance(
            tf32={
                "requested_allow_tf32": False,
                "cuda_matmul_allow_tf32": False,
                "cudnn_allow_tf32": False,
                "cuda_matmul_fp32_tf32": False,
                "cpu_mkldnn_untouched": True,
            },
            model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
            transformers_version="5.17.0",
            device="cpu",
            dtype="float32",
        ),
        authorization_value=key,
        signals=SignalContext(
            SignalPolicy(13, False, False), Replication(True, ()), None, "c" * 64
        ),
    )
    auth = {"Authorization": key}
    try:
        assert adapter.startups_total == 0
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            posted = await client.post(
                "/v1/segment",
                files={
                    "metadata": (
                        "metadata.json",
                        metadata.model_dump_json().encode(),
                        "application/json",
                    ),
                    "image": ("source.png", data, "image/png"),
                },
                headers=auth,
            )
            info = await client.get("/v1/service-info", headers=auth)
        assert posted.status_code == 200
        assert adapter.startups_total == 1
        block = info.json()["signals"]["cold_start"]
        assert block["cold_starts_total"] == 1
        assert isinstance(block["seconds_last"], float) and block["seconds_last"] > 0
        assert block["load_scope"] == "worker_spawn_to_ready"
        assert block["load_seconds_last"] == adapter.snapshot().last_startup_seconds
    finally:
        service.close()
    assert_reaped(adapter)


def test_close_kills_active_hung_child_and_joins_scheduler(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root, "hang")
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1024,
            max_request_body_bytes=4096,
            max_queries_per_request=2,
            max_query_bytes=64,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: adapter,
    )
    errors: list[BaseException] = []

    def submit() -> None:
        try:
            service.segment(item())
        except BaseException as error:
            errors.append(error)

    caller = threading.Thread(target=submit)
    caller.start()
    deadline = time.monotonic() + 2
    while not adapter._owned_process_id() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert adapter._owned_process_id() is not None
    service.close()
    caller.join(timeout=2)
    assert not caller.is_alive()
    assert errors
    assert service.snapshot().worker_count == 0
    assert_reaped(adapter)


def test_startup_failure_closes_owned_handles_and_clean_retry_works(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FixtureAdapter(venv_root)
    windows = sys.platform == "win32"
    owner = process_module.WindowsJob if windows else process_module.subprocess
    method_name = "spawn_project_python" if windows else "Popen"
    original = getattr(owner, method_name)

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("test-owned launch failure")

    monkeypatch.setattr(owner, method_name, fail)
    with pytest.raises(OSError):
        adapter.process_batch((item(),))
    assert adapter._job is None and adapter._log is None and adapter._process is None
    assert adapter.snapshot().cleanup_verified
    monkeypatch.setattr(owner, method_name, original)
    adapter.process_batch((item(),))
    assert_reaped(adapter)


@pytest.mark.parametrize("flag", [None, "not-an-integer"])
def test_windows_invalid_hidden_window_capability_fails_closed(
    monkeypatch: pytest.MonkeyPatch, flag: object | None
) -> None:
    monkeypatch.setattr(process_module.sys, "platform", "win32")
    if flag is None:
        monkeypatch.delattr(process_module.subprocess, "CREATE_NO_WINDOW", raising=False)
    else:
        monkeypatch.setattr(process_module.subprocess, "CREATE_NO_WINDOW", flag, raising=False)
    with pytest.raises(process_module.ProcessOwnershipError, match="hidden-child"):
        process_module._worker_creation_flags()


def test_the_child_rebuilds_exactly_the_parents_config_from_the_launch_frame(
    venv_root: Path,
) -> None:
    # No field of the child's config may come from a source default (decision 315).
    for persistent in (False, True):
        adapter = FixtureAdapter(venv_root, persistent=persistent)
        command = Sam3ProcessAdapter._command(adapter, 1)
        launch = json.loads(command[command.index("--launch") + 1])
        assert launch["shutdown_seconds"] == 0.1 and launch["kill_seconds"] == 0.5
        assert Sam3ProcessConfig.from_launch(launch, venv_root) == adapter.config


def _config_arguments(root: Path) -> dict[str, object]:
    return {
        "project_root": root,
        "adapter": Sam3AdapterConfig(
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            max_response_bytes=128 * 1024 * 1024,
            snapshot_path=root / "models/sam3",
            device="cpu",
            dtype="float32",
            attention_backend="sdpa",
            ram_budget_bytes=4 << 30,
        ),
        "startup_timeout_seconds": 30.0,
        "request_timeout_seconds": 5.0,
        "max_image_bytes": 1024,
        "max_frame_bytes": 4096,
        "max_response_bytes": 4096,
        "shutdown_seconds": 1.0,
        "kill_seconds": 1.0,
        "cpu_threads": 1,
        "persistent": False,
    }


def test_every_process_config_field_is_required(venv_root: Path) -> None:
    arguments = _config_arguments(venv_root)
    Sam3ProcessConfig(**arguments)  # type: ignore[arg-type]
    assert {field.name for field in dataclasses.fields(Sam3ProcessConfig)} == set(arguments)
    for name in arguments:
        incomplete = {key: value for key, value in arguments.items() if key != name}
        with pytest.raises(TypeError):
            Sam3ProcessConfig(**incomplete)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["startup_timeout_seconds", "request_timeout_seconds"])
@pytest.mark.parametrize("field_b", ["shutdown_seconds", "kill_seconds"])
def test_time_budgets_have_no_source_ceiling_and_stay_finite_and_positive(
    venv_root: Path, field: str, field_b: str
) -> None:
    arguments = _config_arguments(venv_root)
    # Decision 315: a deployment may budget more than an hour; the old 3600 s ceiling is gone.
    Sam3ProcessConfig(**{**arguments, field: 7200.0, field_b: 86_400.0})  # type: ignore[arg-type]
    for invalid in (0, -1.0, float("nan"), float("inf"), True, None, "5"):
        for name in (field, field_b):
            with pytest.raises(ValueError, match="time budgets"):
                Sam3ProcessConfig(**{**arguments, name: invalid})  # type: ignore[arg-type]


def test_the_response_budget_is_a_required_integer_within_the_frame(venv_root: Path) -> None:
    arguments = _config_arguments(venv_root)
    for invalid in (None, 0, -1, 4097, True, 1.5):
        with pytest.raises(ValueError):
            changed = {**arguments, "max_response_bytes": invalid}
            Sam3ProcessConfig(**changed)  # type: ignore[arg-type]


def test_fixed_production_command_binds_root_venv_and_no_user_metadata(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root)
    command = Sam3ProcessAdapter._command(adapter, 1)
    assert command[0] == str(project_python(venv_root))
    assert command[1:3] == ["-m", "image_correction.sam3_worker"]
    assert "request_id" not in " ".join(command)
    launch = json.loads(command[command.index("--launch") + 1])
    assert launch["startup_timeout_seconds"] == adapter.config.startup_timeout_seconds
    assert launch["request_timeout_seconds"] == adapter.config.request_timeout_seconds == 2.0
    # The child imports the parent's code, whatever the venv's editable install points at.
    assert launch["package_root"] == str(worker_package_root())
    assert worker_package_root() == Path(image_correction.__file__).resolve().parents[1]
    checked = subprocess.run(
        [
            command[0],
            "-c",
            "import sys; from pathlib import Path; import image_correction.sam3_service; "
            "assert 'torch' not in sys.modules; assert 'transformers' not in sys.modules; "
            "assert str(Path(image_correction.__file__).resolve().parents[1]) == sys.argv[1]",
            launch["package_root"],
        ],
        env=project_worker_environment(adapter.config),
        cwd=venv_root,
        capture_output=True,
        timeout=30,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    assert checked.returncode == 0


@pytest.mark.parametrize(
    "change",
    [
        {"max_image_bytes": 0},
        {"max_frame_bytes": 0},
        {"max_response_bytes": 0},
        {"max_response_bytes": 1024 * 1024 + 1},
        {"cpu_threads": 0},
        {"shutdown_seconds": float("nan")},
        {"kill_seconds": -1},
        {"request_timeout_seconds": float("inf")},
    ],
)
def test_process_configuration_rejects_unbounded_limits(venv_root: Path, change: dict) -> None:
    config = FixtureAdapter(venv_root).config
    with pytest.raises(ValueError):
        replace(config, **change)


def test_external_snapshot_escape_is_rejected_before_spawn(venv_root: Path) -> None:
    config = FixtureAdapter(venv_root).config
    with pytest.raises(ValueError, match="inside the project"):
        replace(
            config,
            adapter=replace(config.adapter, snapshot_path=venv_root.parent / "outside-model"),
        )


def test_protocol_partial_write_round_trip_and_closed_writer() -> None:
    class PartialWriter(io.BytesIO):
        def write(self, value: bytes) -> int:
            return super().write(value[:3])

    stream = PartialWriter()
    payload = batch_payload((item(),), 1)
    write_frame(stream, payload, 4096)
    stream.seek(0)
    parsed = parse_batch(read_frame(stream, 4096), 1, 1024)
    assert parsed == (item(),)

    class ClosedWriter(io.BytesIO):
        def write(self, value: bytes) -> int:
            return 0

    with pytest.raises(WorkerProtocolError, match="closed"):
        write_frame(ClosedWriter(), payload, 4096)


def test_response_envelope_rejects_generation_count_and_typed_data() -> None:
    with pytest.raises(WorkerProtocolError, match="identity"):
        parse_responses(envelope(2, "result", responses=[]), 1, (item(),))
    with pytest.raises(WorkerProtocolError, match="count"):
        parse_responses(envelope(1, "result", responses=[]), 1, (item(),))
    with pytest.raises(WorkerProtocolError, match="invalid"):
        parse_responses(envelope(1, "result", responses=[{"request_id": "wrong"}]), 1, (item(),))


@pytest.mark.parametrize(
    "payload",
    [
        {"items": []},
        {"items": [None]},
        {"items": [{"request": {}, "image_base64": 2}]},
        {"items": [{"request": {}, "image_base64": "%%%"}]},
    ],
)
def test_worker_rejects_malformed_batch_data(payload: dict) -> None:
    with pytest.raises(WorkerProtocolError):
        parse_batch(envelope(1, "run", **payload), 1, 1024)


def test_parent_rejects_frame_budget_and_duplicate_identity_before_spawn(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root)
    with pytest.raises(WorkerProtocolError):
        adapter.process_batch(())
    with pytest.raises(WorkerProtocolError):
        adapter.process_batch((item(), item()))
    with pytest.raises(WorkerProtocolError):
        adapter.process_batch((replace(item(), image_bytes=b"x" * (1024 * 1024 + 1)),))
    # Base64 expansion of a legal image still cannot exceed the aggregate IPC budget.
    with pytest.raises(WorkerProtocolError, match="frame budget"):
        adapter.process_batch((replace(item(), image_bytes=b"x" * (1024 * 1024)),))
    assert adapter.snapshot().generation == 0


def test_owned_job_or_group_sampler_observes_real_fixture_allocation_and_reaps(
    venv_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FixtureAdapter(venv_root, "hang_after_response")
    adapter.config = replace(adapter.config, request_timeout_seconds=5.0)
    errors: list[BaseException] = []
    responded = threading.Event()
    allow_cleanup = threading.Event()
    original_stop = adapter._stop

    def hold_after_response(reason: str, *, graceful: bool) -> None:
        if graceful:
            responded.set()
            assert allow_cleanup.wait(timeout=3.0)
        original_stop(reason, graceful=graceful)

    monkeypatch.setattr(adapter, "_stop", hold_after_response)
    monkeypatch.setattr(
        smoke_module,
        "_resource_sample",
        lambda *_: {
            "process_rss_bytes": 0,
            "board_gpu_memory": [],
        },
    )

    def invoke() -> None:
        try:
            adapter.process_batch((item(timeout=5.0),))
        except BaseException as error:
            errors.append(error)

    caller = threading.Thread(target=invoke)
    caller.start()
    sample: dict[str, object] = {}
    try:
        # The fixture allocates/touches 32 MiB before emitting its response.
        # Holding this verified response briefly makes the measurement deterministic.
        assert responded.wait(timeout=3.0)
        members = adapter._owned_process_ids()
        sample = smoke_module._sample_owned_resources(os.getpid(), (), members)
        assert isinstance(sample.get("compute_children_rss_bytes"), int)
        assert sample["compute_children_rss_bytes"] >= 32 * 1024 * 1024
        assert sample["compute_children_running"] >= 1
        assert "pid" not in repr(sample).lower()
    finally:
        allow_cleanup.set()
        caller.join(timeout=2.0)
        adapter.close()
    assert not caller.is_alive()
    assert not errors
    assert adapter._owned_process_ids() == ()
    assert_reaped(adapter)


def test_persistent_child_serves_further_batches_without_a_restart_and_reports_memory(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "persistent", persistent=True)
    try:
        assert adapter.residency_report() is None
        assert adapter.process_batch((item(1, timeout=CI_CHILD_DEADLINE_SECONDS),))
        report = adapter.residency_report()
        assert report is not None and report.rss_bytes == 48 * 1024 * 1024
        assert adapter.releases_memory_by_process_exit
        first = adapter.children[0]
        assert first.poll() is None and adapter.snapshot().generation == 1
        assert adapter.process_batch((item(2, timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert len(adapter.children) == 1 and first.poll() is None
        assert adapter.snapshot().generation == 1
    finally:
        adapter.unload()
    assert adapter.children[0].poll() is not None
    assert adapter.residency_report() is None


def test_persistent_unload_reaps_the_resident_child(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root, "persistent", persistent=True)
    adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))
    adapter.unload()
    assert_reaped(adapter)
    assert adapter.residency_report() is None


def test_persistent_child_that_reports_nothing_is_resident_without_a_report(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "persistent_unmeasured", persistent=True)
    try:
        adapter.process_batch((item(timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert adapter.residency_report() is None
        assert adapter.children[0].poll() is None
    finally:
        adapter.unload()


def test_persistent_crash_on_a_resident_batch_is_reaped_and_next_batch_restarts(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "persistent_crash_second", persistent=True)
    try:
        adapter.process_batch((item(1, timeout=CI_CHILD_DEADLINE_SECONDS),))
        with pytest.raises(WorkerProtocolError):
            adapter.process_batch((item(2, timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert_reaped(adapter)
        assert adapter.residency_report() is None
        adapter.mode = "persistent"
        adapter.process_batch((item(3, timeout=CI_CHILD_DEADLINE_SECONDS),))
        assert len(adapter.children) == 2 and adapter.snapshot().generation == 2
    finally:
        adapter.unload()


def test_persistent_hang_on_a_resident_batch_hits_the_deadline_and_kills_the_child(
    venv_root: Path,
) -> None:
    adapter = FixtureAdapter(venv_root, "persistent_hang_second", persistent=True)
    try:
        adapter.process_batch((item(1, timeout=CI_CHILD_DEADLINE_SECONDS),))
        with pytest.raises(ServiceDeadlineError):
            adapter.process_batch((item(2, timeout=0.8),))
        assert_reaped(adapter)
        assert adapter.residency_report() is None
    finally:
        adapter.unload()


def test_persistent_flag_must_be_a_strict_boolean(venv_root: Path) -> None:
    adapter = FixtureAdapter(venv_root)
    with pytest.raises(ValueError, match="persistent"):
        replace(adapter.config, persistent=1)
