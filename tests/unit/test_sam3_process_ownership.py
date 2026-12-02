"""OS ownership failure contracts using explicit native-call doubles."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import image_correction.sam3_process_ownership as ownership
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS


class NativeCall:
    def __init__(self, result: int) -> None:
        self.result = result
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object) -> int:
        self.calls.append(args)
        return self.result


def fake_kernel(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    kernel = SimpleNamespace(
        **{
            name: NativeCall(value)
            for name, value in {
                "CreateJobObjectW": 100,
                "SetInformationJobObject": 1,
                "QueryInformationJobObject": 1,
                "OpenProcess": 200,
                "AssignProcessToJobObject": 1,
                "TerminateJobObject": 1,
                "CloseHandle": 1,
            }.items()
        }
    )
    monkeypatch.setattr(ownership, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ownership.ctypes, "WinDLL", lambda *_, **__: kernel, raising=False)
    return kernel


@pytest.mark.parametrize("function", ["CreateJobObjectW", "SetInformationJobObject"])
def test_job_setup_failure_is_explicit_and_created_handle_closes(
    monkeypatch: pytest.MonkeyPatch, function: str
) -> None:
    kernel = fake_kernel(monkeypatch)
    getattr(kernel, function).result = 0
    with pytest.raises(ownership.ProcessOwnershipError):
        ownership.WindowsJob()
    if function == "SetInformationJobObject":
        assert kernel.CloseHandle.calls == [(100,)]


@pytest.mark.parametrize("function", ["OpenProcess", "AssignProcessToJobObject"])
def test_job_assignment_failure_closes_temporary_process_handle(
    monkeypatch: pytest.MonkeyPatch, function: str
) -> None:
    kernel = fake_kernel(monkeypatch)
    job = ownership.WindowsJob()
    getattr(kernel, function).result = 0
    with pytest.raises(ownership.ProcessOwnershipError):
        job.assign(42)
    if function == "AssignProcessToJobObject":
        assert kernel.CloseHandle.calls == [(200,)]
    job.close()
    assert job._handle is None


def test_job_termination_and_close_failures_preserve_ownership(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kernel = fake_kernel(monkeypatch)
    job = ownership.WindowsJob()
    job.assign(42)
    kernel.TerminateJobObject.result = 0
    with pytest.raises(ownership.ProcessOwnershipError):
        job.terminate()
    assert job._handle == 100
    kernel.CloseHandle.result = 0
    with pytest.raises(ownership.ProcessOwnershipError):
        job.close()
    assert job._handle == 100
    kernel.CloseHandle.result = 1
    job.close()
    job.close()
    assert job._handle is None


@pytest.mark.parametrize("poll", [0.125, 2 * WAIT_PLATFORM_MAX_SECONDS])
def test_windows_job_reap_bounds_the_native_poll_sleep(poll: float) -> None:
    job = object.__new__(ownership.WindowsJob)
    job._handle = 100
    job._reap_handles = []
    delays: list[float] = []
    with (
        patch.object(job, "_retain_reap_processes"),
        patch.object(job, "_active_processes", side_effect=[1, 1, 0]),
        patch.object(job, "terminate") as terminate,
        patch.object(job, "close") as close,
        patch.object(
            ownership, "time", SimpleNamespace(monotonic=lambda: 0.0, sleep=delays.append)
        ),
    ):
        job.reap_tree(None, seconds=3 * WAIT_PLATFORM_MAX_SECONDS, poll_seconds=poll)
    terminate.assert_called_once()
    close.assert_called_once()
    assert delays == [min(poll, WAIT_PLATFORM_MAX_SECONDS)]


@pytest.mark.parametrize("return_code,parent", [(0, 42), (-1, 42), (0, 99)])
def test_linux_parent_death_guard_rejects_failed_primitive_or_racing_parent(
    monkeypatch: pytest.MonkeyPatch, return_code: int, parent: int
) -> None:
    prctl = NativeCall(return_code)
    monkeypatch.setattr(ownership, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(ownership, "signal", SimpleNamespace(SIGKILL=9))
    monkeypatch.setattr(ownership.ctypes, "CDLL", lambda *_, **__: SimpleNamespace(prctl=prctl))
    monkeypatch.setattr(ownership, "os", SimpleNamespace(getppid=lambda: parent))
    if return_code == 0 and parent == 42:
        ownership.establish_linux_parent_death(42)
    else:
        with pytest.raises(ownership.ProcessOwnershipError):
            ownership.establish_linux_parent_death(42)
    assert prctl.calls == [(1, ownership.signal.SIGKILL, 0, 0, 0)]


def test_platform_primitives_fail_explicitly_on_unsupported_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ownership, "sys", SimpleNamespace(platform="unsupported"))
    with pytest.raises(ownership.ProcessOwnershipError):
        ownership.WindowsJob()
    with pytest.raises(ownership.ProcessOwnershipError):
        ownership.establish_linux_parent_death(42)


def test_job_query_enumerates_launcher_and_descendant_with_bounded_native_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kernel = fake_kernel(monkeypatch)
    job = ownership.WindowsJob()

    def query(
        handle: int, information_class: int, buffer: object, size: int, returned: object
    ) -> int:
        assert handle == 100 and information_class == 3
        payload = buffer._obj
        assert len(payload.ProcessIdList) == 4
        assert size == ownership.ctypes.sizeof(payload)
        payload.NumberOfAssignedProcesses = 2
        payload.NumberOfProcessIdsInList = 2
        payload.ProcessIdList[0] = 43
        payload.ProcessIdList[1] = 42
        return 1

    kernel.QueryInformationJobObject = query
    assert job.process_ids(max_processes=4) == (42, 43)
    with pytest.raises(ValueError):
        job.process_ids(max_processes=ownership.MAX_OWNED_PROCESSES + 1)
    job.close()
    assert job.process_ids() == ()


@pytest.mark.parametrize("error_code,match", [(234, "exceeded"), (5, "enumeration failed")])
def test_job_query_failure_never_returns_partial_ownership(
    monkeypatch: pytest.MonkeyPatch,
    error_code: int,
    match: str,
) -> None:
    kernel = fake_kernel(monkeypatch)
    job = ownership.WindowsJob()
    kernel.QueryInformationJobObject.result = 0
    monkeypatch.setattr(ownership.ctypes, "get_last_error", lambda: error_code, raising=False)
    with pytest.raises(ownership.ProcessOwnershipError, match=match):
        job.process_ids()
    assert job._handle == 100
    job.close()


def test_job_query_without_windows_last_error_capability_fails_generically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kernel = fake_kernel(monkeypatch)
    job = ownership.WindowsJob()
    kernel.QueryInformationJobObject.result = 0
    monkeypatch.delattr(ownership.ctypes, "get_last_error", raising=False)
    with pytest.raises(ownership.ProcessOwnershipError, match="enumeration failed"):
        job.process_ids()
    job.close()


@pytest.mark.parametrize(
    "assigned,listed,identities",
    [(1, 2, (42, 43)), (2, 1, (42,)), (2, 2, (42, 42)), (2, 2, (0, 43))],
)
def test_job_query_rejects_invalid_counts_and_identities(
    monkeypatch: pytest.MonkeyPatch,
    assigned: int,
    listed: int,
    identities: tuple[int, ...],
) -> None:
    kernel = fake_kernel(monkeypatch)
    job = ownership.WindowsJob()

    def query(_handle: int, _class: int, buffer: object, _size: int, _returned: object) -> int:
        payload = buffer._obj
        payload.NumberOfAssignedProcesses = assigned
        payload.NumberOfProcessIdsInList = listed
        for index, pid in enumerate(identities):
            payload.ProcessIdList[index] = pid
        return 1

    kernel.QueryInformationJobObject = query
    with pytest.raises(ownership.ProcessOwnershipError, match="invalid"):
        job.process_ids(max_processes=2)
    assert job._handle == 100
    job.close()


def test_linux_group_sampling_binds_session_and_handles_disappearing_processes(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = []
    for pid, stat in (
        (42, b"42 (python leader) S 1 42 42 0"),
        (43, b"43 (python ) child) S 42 42 42 0"),
        (44, b"44 (unrelated) S 1 44 44 0"),
        (45, b"malformed-or-disappearing"),
    ):
        directory = project_tmp / str(pid)
        directory.mkdir(exist_ok=True)
        (directory / "stat").write_bytes(stat)
        entries.append(SimpleNamespace(name=str(pid), path=str(directory)))
    entries.append(SimpleNamespace(name="self", path="unused"))
    monkeypatch.setattr(ownership, "os", SimpleNamespace(scandir=lambda _: nullcontext(entries)))
    assert ownership.linux_process_group_ids(42) == (42, 43)


def test_linux_sampling_keeps_exec_leader_when_procfs_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def denied(_: str) -> object:
        raise OSError("test-owned procfs denial")

    monkeypatch.setattr(ownership, "os", SimpleNamespace(scandir=denied))
    assert ownership.linux_process_group_ids(42) == (42,)
