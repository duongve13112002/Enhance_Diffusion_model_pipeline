"""No-model qualification for creation-time Windows Job ownership."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import image_correction.sam3_process_ownership as ownership
from image_correction.sam3_process_ownership import (
    ProcessOwnershipError,
    WindowsJob,
    WindowsOwnedProcess,
    _validate_windows_launch,
)
from tests.support.bounded_io import bounded_read, bounded_readline
from tests.support.project_venv import build_project_venv_root


def _project_python(project_root: Path) -> Path:
    return project_root / ".venv" / "Scripts" / "python.exe"


@pytest.fixture
def synthetic_windows_root(project_tmp: Path) -> Path:
    executable = _project_python(project_tmp)
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"test-only executable marker")
    (project_tmp / ".venv" / "pyvenv.cfg").write_text(
        "include-system-site-packages = false\n", encoding="utf-8"
    )
    (project_tmp / "other.exe").write_bytes(b"test-only wrong executable")
    return project_tmp


def test_atomic_launch_validation_rejects_non_venv_interpreter_and_flags(
    synthetic_windows_root: Path,
) -> None:
    project_root = synthetic_windows_root
    executable = _project_python(project_root)
    with pytest.raises(ProcessOwnershipError, match="isolated project Python"):
        _validate_windows_launch(
            project_root,
            [str(project_root / "other.exe"), "-c", "pass"],
            project_root,
            {"PATH": "test"},
            0,
            1.0,
        )
    with pytest.raises(ValueError, match="flags"):
        _validate_windows_launch(
            project_root,
            [str(executable), "-c", "pass"],
            project_root,
            {"PATH": "test"},
            0x01000000,
            1.0,
        )


@pytest.mark.parametrize(
    "argv,environment,match",
    [
        (["-c", "bad\0arg"], {"PATH": "test"}, "arguments"),
        (["-c", "pass"], {"A=B": "value"}, "environment entry"),
        (["-c", "pass"], {"PATH": "one", "path": "two"}, "duplicate"),
        (["-c", "pass"], {"PATH": "bad\0value"}, "environment entry"),
    ],
)
def test_atomic_launch_rejects_malformed_text_before_native_create(
    synthetic_windows_root: Path,
    argv: list[str],
    environment: dict[str, str],
    match: str,
) -> None:
    project_root = synthetic_windows_root
    with pytest.raises(ValueError, match=match):
        _validate_windows_launch(
            project_root,
            [str(_project_python(project_root)), *argv],
            project_root,
            environment,
            0,
            1.0,
        )


def test_atomic_launch_accepts_windows_drive_pseudo_environment_key(
    synthetic_windows_root: Path,
) -> None:
    root = synthetic_windows_root
    _, _, _, environment = _validate_windows_launch(
        root,
        [str(_project_python(root)), "-c", "pass"],
        root,
        {"=C:": "C:\\work", "PATH": "test"},
        0,
        1.0,
    )
    assert environment.startswith("=C:=C:\\work\0")


@pytest.mark.parametrize(
    "argv_suffix,environment,flags,cleanup_timeout,match",
    [
        (["-c", "pass"], {}, 0, 1.0, "environment"),
        (["-c", "pass"], {"PATH": "test"}, 0, 0.0, "cleanup timeout"),
        (["-c", "pass"], {"PATH": "test"}, 0, float("inf"), "cleanup timeout"),
        (["-c", "pass"], {"PATH": "test"}, True, 1.0, "flags"),
        (["-c", "x" * 32768], {"PATH": "test"}, 0, 1.0, "command line"),
    ],
)
def test_atomic_launch_bounds_operational_inputs(
    synthetic_windows_root: Path,
    argv_suffix: list[str],
    environment: dict[str, str],
    flags: int,
    cleanup_timeout: float,
    match: str,
) -> None:
    root = synthetic_windows_root
    with pytest.raises(ValueError, match=match):
        _validate_windows_launch(
            root,
            [str(_project_python(root)), *argv_suffix],
            root,
            environment,
            flags,
            cleanup_timeout,
        )


def test_atomic_launch_rejects_relative_executable_and_nonisolated_venv(
    synthetic_windows_root: Path,
) -> None:
    root = synthetic_windows_root
    with pytest.raises(ProcessOwnershipError, match="isolated"):
        _validate_windows_launch(
            root,
            [".venv/Scripts/python.exe", "-c", "pass"],
            root,
            {"PATH": "test"},
            0,
            1.0,
        )
    (root / ".venv" / "pyvenv.cfg").write_text(
        "include-system-site-packages = true\n", encoding="utf-8"
    )
    with pytest.raises(ProcessOwnershipError, match="isolated"):
        _validate_windows_launch(
            root,
            [str(_project_python(root)), "-c", "pass"],
            root,
            {"PATH": "test"},
            0,
            1.0,
        )


def test_atomic_launch_rejects_oversized_environment(
    synthetic_windows_root: Path,
) -> None:
    root = synthetic_windows_root
    with pytest.raises(ValueError, match="environment exceeds"):
        _validate_windows_launch(
            root,
            [str(_project_python(root)), "-c", "pass"],
            root,
            {"TEST": "x" * 32768},
            0,
            1.0,
        )


@pytest.mark.parametrize(
    "wait_result,exit_ok,close_ok,expected",
    [
        (0x102, True, True, "timeout"),
        (0xFFFFFFFF, True, True, "wait failed"),
        (0, False, True, "exit status"),
        (0, True, False, "handle did not close"),
    ],
)
def test_owned_process_fake_native_errors_are_explicit(
    wait_result: int,
    exit_ok: bool,
    close_ok: bool,
    expected: str,
) -> None:
    def exit_code(_handle: int, code: Any) -> int:
        code._obj.value = 0
        return int(exit_ok)

    kernel = SimpleNamespace(
        WaitForSingleObject=lambda *_: wait_result,
        GetExitCodeProcess=exit_code,
        CloseHandle=lambda *_: int(close_ok),
    )
    job = object.__new__(WindowsJob)
    job._kernel = kernel
    job._handle = 100
    process = WindowsOwnedProcess(job, 200, 300, None, None, 1.0)
    if expected == "timeout":
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=0.01)
    else:
        with pytest.raises(ProcessOwnershipError, match=expected):
            process.wait(timeout=0.01)


def test_owned_process_fake_wait_none_and_cached_exit_code() -> None:
    observed_waits: list[int] = []

    def wait(_handle: int, milliseconds: int) -> int:
        observed_waits.append(milliseconds)
        return 0

    def exit_code(_handle: int, code: Any) -> int:
        code._obj.value = 7
        return 1

    kernel = SimpleNamespace(
        WaitForSingleObject=wait,
        GetExitCodeProcess=exit_code,
        CloseHandle=lambda *_: 1,
    )
    job = object.__new__(WindowsJob)
    job._kernel = kernel
    job._handle = 100
    process = WindowsOwnedProcess(job, 200, 300, None, None, 1.0)
    assert process.wait() == 7
    assert observed_waits == [0xFFFFFFFF]
    assert process.poll() == 7
    assert process.wait(timeout=0) == 7
    process.close()


def test_owned_process_does_not_cache_exit_until_process_handle_closes() -> None:
    close_attempts = 0

    def close_handle(_handle: int) -> int:
        nonlocal close_attempts
        close_attempts += 1
        return int(close_attempts > 1)

    def exit_code(_handle: int, code: Any) -> int:
        code._obj.value = 7
        return 1

    job = object.__new__(WindowsJob)
    job._kernel = SimpleNamespace(
        WaitForSingleObject=lambda *_: 0,
        GetExitCodeProcess=exit_code,
        CloseHandle=close_handle,
    )
    job._handle = 100
    process = WindowsOwnedProcess(job, 200, 300, None, None, 1.0)
    with pytest.raises(ProcessOwnershipError, match="handle did not close"):
        process.poll()
    assert process.returncode is None and process._handle == 200
    assert process.poll() == 7
    assert process.returncode == 7 and process._handle is None
    assert close_attempts == 2


def test_owned_process_close_preserves_keyboard_interrupt_after_reaping() -> None:
    import io

    closed_handles: list[int] = []

    def interrupted_termination(_handle: int, _code: int) -> int:
        raise KeyboardInterrupt("test-owned interruption")

    def close_handle(handle: int) -> int:
        closed_handles.append(handle)
        return 1

    def exit_code(_handle: int, code: Any) -> int:
        code._obj.value = 1
        return 1

    waits = iter((0x102, 0))
    job = object.__new__(WindowsJob)
    job._kernel = SimpleNamespace(
        WaitForSingleObject=lambda *_: next(waits),
        TerminateJobObject=interrupted_termination,
        GetExitCodeProcess=exit_code,
        CloseHandle=close_handle,
    )
    job._handle = 100
    job._failed_process_handle = None
    job._failed_cleanup_timeout_seconds = None
    job._failed_thread_handle = None
    stdin = io.BytesIO()
    stdout = io.BytesIO()
    process = WindowsOwnedProcess(job, 200, 300, stdin, stdout, 1.0)
    with pytest.raises(KeyboardInterrupt, match="test-owned interruption"):
        process.close()
    assert stdin.closed and stdout.closed
    assert process._handle is None and process.returncode == 1
    assert job._handle is None
    assert closed_handles == [100, 200]


@pytest.fixture
def real_windows_root(project_tmp: Path) -> Path:
    """A test-owned root whose ``.venv`` really launches the running interpreter."""

    return build_project_venv_root(project_tmp)


def test_windows_wait_bound_handles_extreme_finite_timeout() -> None:
    assert ownership._bounded_windows_wait_milliseconds(1e308) == 0xFFFFFFFE
    assert ownership._bounded_windows_wait_milliseconds(0.001) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows extended path aliases")
def test_atomic_launch_accepts_extended_drive_alias_of_same_venv_executable(
    synthetic_windows_root: Path,
) -> None:
    project_root = synthetic_windows_root
    executable = _project_python(project_root)
    selected, _, _, _ = _validate_windows_launch(
        project_root,
        ["\\\\?\\" + str(executable), "-c", "pass"],
        project_root,
        {"PATH": "test"},
        0,
        1.0,
    )
    assert selected.samefile(executable)


def test_missing_atomic_windows_api_fails_before_child_creation() -> None:
    from image_correction.sam3_process_ownership import _configure_windows_spawn_api

    with pytest.raises(ProcessOwnershipError, match="InitializeProcThreadAttributeList"):
        _configure_windows_spawn_api(SimpleNamespace())


@pytest.mark.parametrize(
    "failure_stage,expected_created",
    [
        ("size", False),
        ("initialize", False),
        ("job_attribute", False),
        ("handle_attribute", False),
        ("create", False),
        ("association", True),
        ("rollback_interrupt", True),
        ("resume", True),
        ("thread_close", True),
        ("none", True),
    ],
)
def test_atomic_native_path_fails_closed_with_cross_platform_kernel_double(
    synthetic_windows_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_stage: str,
    expected_created: bool,
) -> None:
    class Call:
        def __init__(self, action: Any) -> None:
            self.action = action
            self.calls: list[tuple[Any, ...]] = []

        def __call__(self, *args: Any) -> Any:
            self.calls.append(args)
            return self.action(*args)

    def initialize(attributes: object, _count: int, _flags: int, size: Any) -> int:
        if attributes is None:
            size._obj.value = 0 if failure_stage == "size" else 1024
            return 0
        return int(failure_stage != "initialize")

    seen_attributes: list[int] = []
    inherited_handles: tuple[int, ...] = ()

    def update(
        _list: object,
        _flags: int,
        attribute: int,
        value: object,
        _length: int,
        _previous: object,
        _return_size: object,
    ) -> int:
        nonlocal inherited_handles
        seen_attributes.append(attribute)
        if attribute == 0x00020002:
            array = ctypes.cast(cast(Any, value), ctypes.POINTER(ctypes.c_void_p * 3)).contents
            assert all(handle is not None for handle in array)
            inherited_handles = tuple(int(cast(int, handle)) for handle in array)
        if failure_stage == "job_attribute" and attribute == 0x0002000D:
            return 0
        if failure_stage == "handle_attribute" and attribute == 0x00020002:
            return 0
        return 1

    def create(*args: Any) -> int:
        if failure_stage == "create":
            return 0
        payload = args[-1]._obj
        payload.hProcess = 101
        payload.hThread = 102
        payload.dwProcessId = 103
        return 1

    def is_in_job(_process: int, _job: int, associated: Any) -> int:
        associated._obj.value = int(failure_stage not in {"association", "rollback_interrupt"})
        return 1

    def query(
        _handle: int,
        _class: int,
        buffer: Any,
        _size: int,
        _returned: object,
    ) -> int:
        buffer._obj.NumberOfAssignedProcesses = 0
        buffer._obj.NumberOfProcessIdsInList = 0
        return 1

    def exit_code(_handle: int, code: Any) -> int:
        code._obj.value = 0
        return 1

    termination_attempts = 0

    def terminate_process(*_args: object) -> int:
        nonlocal termination_attempts
        termination_attempts += 1
        if failure_stage == "rollback_interrupt" and termination_attempts == 1:
            raise KeyboardInterrupt("test-owned rollback interruption")
        return 1

    def close_handle(handle: int) -> int:
        if failure_stage == "thread_close" and handle == 102:
            return 0
        return 1

    fake = SimpleNamespace(
        InitializeProcThreadAttributeList=Call(initialize),
        UpdateProcThreadAttribute=Call(update),
        DeleteProcThreadAttributeList=Call(lambda *_: None),
        CreateProcessW=Call(create),
        IsProcessInJob=Call(is_in_job),
        ResumeThread=Call(lambda *_: 0xFFFFFFFF if failure_stage == "resume" else 1),
        TerminateProcess=Call(terminate_process),
        TerminateJobObject=Call(lambda *_: 1),
        WaitForSingleObject=Call(lambda *_: 0),
        GetExitCodeProcess=Call(exit_code),
        CloseHandle=Call(close_handle),
        QueryInformationJobObject=Call(query),
    )
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: fd))
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    job = object.__new__(WindowsJob)
    job._kernel = fake
    job._handle = 100
    root = synthetic_windows_root

    def launch() -> WindowsOwnedProcess:
        return ownership._spawn_windows_project_python(
            job,
            project_root=root,
            argv=[str(_project_python(root)), "-c", "pass"],
            cwd=root,
            env={"PATH": "test"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0,
            cleanup_timeout_seconds=1.0,
        )

    if failure_stage == "none":
        process = launch()
        assert process.pid == 103
        assert process.wait(timeout=1.0) == 0
        process.close()
        assert seen_attributes == [0x0002000D, 0x00020002]
        assert len(inherited_handles) == 3
        assert 100 not in inherited_handles
        assert job._handle == 100
    else:
        if failure_stage == "rollback_interrupt":
            with pytest.raises(KeyboardInterrupt, match="rollback interruption"):
                launch()
        else:
            with pytest.raises(ProcessOwnershipError):
                launch()
        assert bool(fake.CreateProcessW.calls) is expected_created or failure_stage == "create"
        if failure_stage in {"association", "rollback_interrupt", "resume", "thread_close"}:
            assert fake.TerminateProcess.calls
            if failure_stage == "rollback_interrupt":
                assert any(call[0] == 100 for call in fake.CloseHandle.calls)
            else:
                assert fake.TerminateJobObject.calls
            assert job._handle is None
            if failure_stage == "rollback_interrupt":
                assert termination_attempts == 2
                assert job._failed_process_handle is None
                assert {100, 101, 102} <= {int(call[0]) for call in fake.CloseHandle.calls}
                for descriptor in inherited_handles:
                    with pytest.raises(OSError):
                        os.fstat(descriptor)
            if failure_stage == "thread_close":
                assert job._failed_thread_handle == 102
                fake.CloseHandle.action = lambda *_: 1
        else:
            assert not fake.TerminateProcess.calls
            assert job._handle == 100
    job.close()


@pytest.mark.parametrize(
    "direct_ok,job_ok,wait_result,job_close_ok,expected",
    [
        (False, True, 0, True, "direct process termination failed"),
        (True, False, 0, True, "Job termination failed"),
        (False, False, 0x102, True, "recovery handle retained"),
        (False, False, 0xFFFFFFFF, False, "recovery handle retained"),
    ],
)
def test_post_create_rollback_reports_api_failures_and_retains_unreaped_handle(
    direct_ok: bool,
    job_ok: bool,
    wait_result: int,
    job_close_ok: bool,
    expected: str,
) -> None:
    class Call:
        def __init__(self, result: int) -> None:
            self.result = result
            self.calls: list[tuple[object, ...]] = []

        def __call__(self, *args: object) -> int:
            self.calls.append(args)
            return self.result

    close_state = {"job_ok": job_close_ok}

    def close_handle(handle: int) -> int:
        return int(close_state["job_ok"]) if handle == 100 else 1

    kernel = SimpleNamespace(
        TerminateProcess=Call(int(direct_ok)),
        TerminateJobObject=Call(int(job_ok)),
        WaitForSingleObject=Call(wait_result),
        CloseHandle=close_handle,
    )
    job = object.__new__(WindowsJob)
    job._kernel = kernel
    job._handle = 100
    job._failed_process_handle = None
    job._failed_cleanup_timeout_seconds = None
    job._failed_thread_handle = None
    _, process_type = ownership._windows_spawn_structures()
    process_info = process_type()
    process_info.hProcess = 200
    errors = ownership._rollback_failed_windows_spawn(job, process_info, 0.01)
    assert any(expected in error for error in errors)
    assert kernel.TerminateProcess.calls
    assert kernel.TerminateJobObject.calls
    if wait_result == 0 and job_close_ok:
        assert process_info.hProcess is None
        assert job._failed_process_handle is None
    else:
        assert process_info.hProcess == 200
        assert job._failed_process_handle == 200
        kernel.WaitForSingleObject.result = 0
        close_state["job_ok"] = True
        job.close()
        assert job._failed_process_handle is None


@pytest.mark.parametrize(
    "terminate_ok,job_close_ok,wait_results",
    [
        (False, True, (0x102, 0)),
        (True, True, (0x102, 0x102)),
        (False, False, (0x102, 0x102)),
    ],
)
def test_owned_process_close_closes_pipes_and_reports_cleanup_failures(
    terminate_ok: bool,
    job_close_ok: bool,
    wait_results: tuple[int, int],
) -> None:
    import io

    responses = iter((0x102, *wait_results))
    closed_handles: list[int] = []

    def wait(_handle: int, _milliseconds: int) -> int:
        return next(responses, 0x102)

    def close_handle(handle: int) -> int:
        closed_handles.append(handle)
        return int(job_close_ok) if handle == 100 else 1

    def exit_code(_handle: int, code: Any) -> int:
        code._obj.value = 1
        return 1

    kernel = SimpleNamespace(
        WaitForSingleObject=wait,
        GetExitCodeProcess=exit_code,
        TerminateJobObject=lambda *_: int(terminate_ok),
        TerminateProcess=lambda *_: 1,
        CloseHandle=close_handle,
    )
    job = object.__new__(WindowsJob)
    job._kernel = kernel
    job._handle = 100
    job._failed_process_handle = None
    job._failed_cleanup_timeout_seconds = None
    job._failed_thread_handle = None
    stdin = io.BytesIO()
    stdout = io.BytesIO()
    process = WindowsOwnedProcess(job, 200, 300, stdin, stdout, 0.01)
    with pytest.raises(ProcessOwnershipError, match=r"Job termination failed|unreaped"):
        process.close()
    assert stdin.closed and stdout.closed
    if terminate_ok or not job_close_ok:
        assert process._handle == 200
        assert 200 not in closed_handles
    else:
        assert process._handle is None
        assert 200 in closed_handles


def test_same_windows_job_rejects_overlapping_spawn_before_second_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = threading.Event()
    release = threading.Event()
    calls: list[int] = []
    job = object.__new__(WindowsJob)
    job._handle = 100
    job._spawn_lock = threading.RLock()
    job._spawn_reserved = False
    monkeypatch.setattr(ownership, "sys", SimpleNamespace(platform="win32"))

    def fake_spawn(_job: WindowsJob, **_kwargs: object) -> Any:
        calls.append(1)
        entered.set()
        assert release.wait(2.0)
        return object()

    monkeypatch.setattr(ownership, "_spawn_windows_project_python", fake_spawn)

    def launch() -> WindowsOwnedProcess:
        return job.spawn_project_python(
            project_root=Path("."),
            argv=["unused"],
            cwd=Path("."),
            env={"PATH": "test"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0,
            cleanup_timeout_seconds=1.0,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(launch)
        assert entered.wait(2.0)
        second = pool.submit(launch)
        release.set()
        assert first.result(timeout=2.0) is not None
        with pytest.raises(ProcessOwnershipError, match="reserved"):
            second.result(timeout=2.0)
    assert calls == [1]


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
def test_injected_create_failure_never_starts_child(
    synthetic_windows_root: Path,
    project_tmp: Path,
) -> None:
    project_root = synthetic_windows_root
    marker = project_tmp / "started.txt"
    job = WindowsJob()
    original = job._kernel

    class FailedCreate:
        calls = 0

        def __call__(self, *args: object) -> int:
            self.calls += 1
            return 0

    failed = FailedCreate()

    class Proxy:
        def __getattr__(self, name: str) -> object:
            return failed if name == "CreateProcessW" else getattr(original, name)

    job._kernel = Proxy()
    try:
        with pytest.raises(ProcessOwnershipError, match="atomic child creation failed"):
            job.spawn_project_python(
                project_root=project_root,
                argv=[
                    str(_project_python(project_root)),
                    "-c",
                    f"from pathlib import Path; Path({str(marker)!r}).write_text('started')",
                ],
                cwd=project_root,
                env=os.environ.copy(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                cleanup_timeout_seconds=5.0,
            )
        assert failed.calls == 1
        assert not marker.exists()
        assert job.process_ids() == ()
    finally:
        job.close()


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
def test_failed_resume_kills_suspended_child_without_running_payload(
    real_windows_root: Path,
    project_tmp: Path,
) -> None:
    project_root = real_windows_root
    marker = project_tmp / "must-not-run.txt"
    job = WindowsJob()
    original = job._kernel
    created_pid: int | None = None

    class FailedResume:
        def __call__(self, *args: object) -> int:
            return 0xFFFFFFFF

    class CreateCall:
        def __call__(self, *args: object) -> int:
            nonlocal created_pid
            result = original.CreateProcessW(*args)
            if result:
                created_pid = int(cast(Any, args[-1])._obj.dwProcessId)
            return int(result)

    class Proxy:
        ResumeThread = FailedResume()
        CreateProcessW = CreateCall()

        def __getattr__(self, name: str) -> object:
            return getattr(original, name)

    job._kernel = Proxy()
    with pytest.raises(ProcessOwnershipError, match="resumed safely"):
        job.spawn_project_python(
            project_root=project_root,
            argv=[
                str(_project_python(project_root)),
                "-c",
                f"from pathlib import Path; Path({str(marker)!r}).write_text('started')",
            ],
            cwd=project_root,
            env=os.environ.copy(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            cleanup_timeout_seconds=5.0,
        )
    assert created_pid is not None
    assert job._handle is None
    assert not marker.exists()
    # A killed process object can outlive termination while other handles (for
    # example an antivirus scanner) are open, so require that it exited rather
    # than that its PID is already unreachable. SYNCHRONIZE | QUERY_LIMITED_INFORMATION.
    remaining = original.OpenProcess(0x00100000 | 0x1000, False, created_pid)
    if remaining:
        try:
            assert original.WaitForSingleObject(remaining, 5000) == 0
        finally:
            original.CloseHandle(remaining)


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
def test_atomic_launch_pipe_and_project_log_round_trip(
    real_windows_root: Path,
    project_tmp: Path,
) -> None:
    project_root = real_windows_root
    log_path = project_tmp / "child.log"
    job = WindowsJob()
    process = None
    try:
        with log_path.open("xb") as log:
            process = job.spawn_project_python(
                project_root=project_root,
                argv=[
                    str(_project_python(project_root)),
                    "-c",
                    "import sys; data=sys.stdin.buffer.read(4); "
                    "sys.stdout.buffer.write(data); sys.stdout.buffer.flush(); "
                    "sys.stderr.write('child-log\\n')",
                ],
                cwd=project_root,
                env=os.environ.copy(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
                cleanup_timeout_seconds=5.0,
            )
            assert process.stdin is not None and process.stdout is not None
            assert process.stdin.write(b"ping") == 4
            process.stdin.close()
            assert bounded_read(process.stdout, 4, what="the echoed ping") == b"ping"
            assert process.wait(timeout=5.0) == 0
        assert log_path.read_bytes().replace(b"\r\n", b"\n") == b"child-log\n"
    finally:
        if process is not None:
            if process.poll() is None:
                job.terminate()
                process.wait(timeout=5.0)
            process.close()
        job.close()


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
def test_real_venv_proxy_and_descendant_are_job_owned_and_reaped(
    real_windows_root: Path,
) -> None:
    project_root = real_windows_root
    executable = _project_python(project_root)
    command = (
        "import os, subprocess, sys; "
        "child=subprocess.Popen([sys.executable, '-c', "
        "'import time; time.sleep(8)'], stdin=subprocess.DEVNULL, "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "print(os.getpid(), child.pid, flush=True); child.wait()"
    )
    environment = os.environ.copy()
    job = WindowsJob()
    process = None
    try:
        process = job.spawn_project_python(
            project_root=project_root,
            argv=[str(executable), "-c", command],
            cwd=project_root,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            cleanup_timeout_seconds=5.0,
        )
        assert process.stdout is not None
        line = bounded_readline(process.stdout, what="the owned proxy's pid line")
        real_pid, descendant_pid = map(int, line.split())
        owned = set(job.process_ids())
        assert {process.pid, real_pid, descendant_pid} <= owned
        job.terminate()
        process.wait(timeout=5.0)
        deadline = time.monotonic() + 5.0
        while job.process_ids() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert job.process_ids() == ()
    finally:
        if process is not None:
            if process.poll() is None:
                job.terminate()
                process.wait(timeout=5.0)
            process.close()
        job.close()


@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows Job Objects")
def test_owned_process_close_cancels_running_job_with_configured_bound(
    real_windows_root: Path,
) -> None:
    project_root = real_windows_root
    job = WindowsJob()
    process = None
    try:
        process = job.spawn_project_python(
            project_root=project_root,
            argv=[
                str(_project_python(project_root)),
                "-c",
                "import time; print('ready', flush=True); time.sleep(8)",
            ],
            cwd=project_root,
            env=os.environ.copy(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            cleanup_timeout_seconds=5.0,
        )
        assert process.stdout is not None
        ready = bounded_readline(process.stdout, what="the job child's ready line")
        assert ready.strip() == b"ready"
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=0)
        process.close()
        assert process.poll() is not None
        assert job.process_ids() == ()
    finally:
        if process is not None:
            process.close()
        job.close()
