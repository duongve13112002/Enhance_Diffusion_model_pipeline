"""Explicit Windows Job Object and Linux parent-death process ownership."""

from __future__ import annotations

import ctypes
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, BinaryIO

from image_correction.wait_limits import bounded_wait

from .paths import ProjectPathError, resolve_project_path, resolve_project_root


class ProcessOwnershipError(RuntimeError):
    """The operating system could not establish required child ownership."""


MAX_OWNED_PROCESSES = 4096


def _bounded_windows_wait_milliseconds(seconds: float) -> int:
    """Keep a finite wait within Win32's non-INFINITE DWORD range."""

    maximum = 0xFFFFFFFE
    return maximum if seconds >= maximum / 1000 else math.ceil(seconds * 1000)


class LinuxDescendantTracker:
    """Diagnose cross-session descendants by stable procfs identity.

    This is not a containment boundary: a child can fork and reparent between
    observations. Callers must not use it alone to certify live ownership.
    """

    leader_pid: int

    def __init__(self, leader_pid: int) -> None:
        if sys.platform != "linux" or leader_pid <= 0:
            raise ProcessOwnershipError("Linux descendant tracking is unavailable")
        self.leader_pid = leader_pid
        self._identities: dict[int, int] = {}
        if leader_pid not in self._scan():
            raise ProcessOwnershipError("Linux owned leader identity is unavailable")
        self.process_ids()

    @staticmethod
    def _scan() -> dict[int, tuple[int, str, int]]:
        found: dict[int, tuple[int, str, int]] = {}
        try:
            with os.scandir("/proc") as entries:
                for count, entry in enumerate(entries):
                    if count >= 131_072:
                        raise ProcessOwnershipError("Linux process enumeration exceeded its bound")
                    if not entry.name.isdecimal():
                        continue
                    try:
                        with (Path(entry.path) / "stat").open("rb") as handle:
                            raw = handle.read(4097)
                    except (FileNotFoundError, ProcessLookupError):
                        continue
                    except OSError as error:
                        raise ProcessOwnershipError(
                            "Linux process enumeration is incomplete"
                        ) from error
                    if len(raw) > 4096:
                        raise ProcessOwnershipError("Linux process identity exceeded its bound")
                    try:
                        fields = raw.rsplit(b")", 1)[1].split()
                        pid = int(entry.name)
                        found[pid] = (int(fields[1]), fields[0].decode("ascii"), int(fields[19]))
                    except (IndexError, ValueError, UnicodeDecodeError) as error:
                        raise ProcessOwnershipError(
                            "Linux process identity is malformed"
                        ) from error
        except OSError as error:
            raise ProcessOwnershipError("Linux process enumeration is unavailable") from error
        return found

    def process_ids(self) -> tuple[int, ...]:
        """Include discovered new-session children, retaining identities after reparenting."""

        found = self._scan()
        for pid, start in self._identities.items():
            if pid in found and found[pid][2] != start:
                raise ProcessOwnershipError("Linux owned process PID identity changed")
        owned: set[int] = set(self._identities)
        owned.add(self.leader_pid)
        changed = True
        while changed:
            previous = len(owned)
            owned.update(pid for pid, (parent, _state, _start) in found.items() if parent in owned)
            if len(owned) > MAX_OWNED_PROCESSES:
                raise ProcessOwnershipError("Linux descendant count exceeded its bound")
            changed = len(owned) != previous
        for pid in owned:
            if pid in found:
                self._identities[pid] = found[pid][2]
        return tuple(
            sorted(pid for pid in owned if pid in found and found[pid][1] not in {"Z", "X"})
        )


def linux_process_group_ids(leader_pid: int) -> tuple[int, ...]:
    """Best-effort procfs group enumeration; the actual exec leader is always included."""

    members = {leader_pid}
    try:
        with os.scandir("/proc") as entries:
            for count, entry in enumerate(entries):
                if count >= 131_072:
                    raise ProcessOwnershipError("Linux process enumeration exceeded its bound")
                if not entry.name.isdecimal():
                    continue
                try:
                    with (Path(entry.path) / "stat").open("rb") as handle:
                        # comm may contain spaces and parentheses; fields after its
                        # final ')' begin with state, ppid, process group, session.
                        fields = handle.read(4096).rsplit(b")", 1)[1].split()
                    if int(fields[2]) == leader_pid and int(fields[3]) == leader_pid:
                        members.add(int(entry.name))
                except (OSError, ValueError, IndexError):
                    continue
                if len(members) > MAX_OWNED_PROCESSES:
                    raise ProcessOwnershipError("Linux owned process count exceeded its bound")
    except OSError:
        # Linux's venv interpreter execs directly; its leader still owns model RSS
        # when procfs enumeration is unavailable in a restricted deployment.
        pass
    return tuple(sorted(members))


def establish_linux_parent_death(expected_parent: int) -> None:
    """Run in the Linux child before reading work or importing model libraries."""

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux parent-death ownership is unavailable")
    library = ctypes.CDLL(None, use_errno=True)
    prctl = library.prctl
    prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    prctl.restype = ctypes.c_int
    if prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != expected_parent:
        raise ProcessOwnershipError("Linux parent-death ownership could not be established")


class WindowsJob:
    """An owned, non-inheritable job that kills all assigned processes on close."""

    _kernel: Any
    _handle: Any | None
    _retain_reap_handle: bool
    _limits_type: type[ctypes.Structure]
    _failed_process_handle: int | None
    _failed_cleanup_timeout_seconds: float | None
    _failed_process_in_job: bool
    _failed_thread_handle: int | None
    _spawn_lock: threading.RLock
    _spawn_reserved: bool
    _tree_reaped = False
    _reap_handles: list[int] | None

    def __init__(self, *, retain_reap_handle: bool = False) -> None:
        if sys.platform != "win32":
            raise ProcessOwnershipError("Windows job ownership is unavailable")
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IoCounters(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_ulonglong)
                for name in (
                    "ReadOperationCount",
                    "WriteOperationCount",
                    "OtherOperationCount",
                    "ReadTransferCount",
                    "WriteTransferCount",
                    "OtherTransferCount",
                )
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimits),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel: Any = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": (
                [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD],
                wintypes.BOOL,
            ),
            "QueryInformationJobObject": (
                [
                    wintypes.HANDLE,
                    ctypes.c_int,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.POINTER(wintypes.DWORD),
                ],
                wintypes.BOOL,
            ),
            "OpenProcess": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(kernel, name)
            function.argtypes = arguments
            function.restype = result
        self._kernel = kernel
        self._retain_reap_handle = retain_reap_handle
        self._limits_type = ExtendedLimits
        self._reap_handles = None
        self._spawn_lock = threading.RLock()
        self._spawn_reserved = False
        self._failed_process_handle = None
        self._failed_cleanup_timeout_seconds = None
        self._failed_process_in_job = False
        self._failed_thread_handle = None
        self._handle = kernel.CreateJobObjectW(None, None)
        if not self._handle:
            raise ProcessOwnershipError("Windows job creation failed")
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(
            self._handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise ProcessOwnershipError("Windows kill-on-close job policy failed")

    def assign(self, pid: int) -> None:
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE, required by the documented API.
        process = self._kernel.OpenProcess(0x0100 | 0x0001, False, pid)
        if not process:
            raise ProcessOwnershipError("Windows child ownership handle failed")
        try:
            if not self._kernel.AssignProcessToJobObject(self._handle, process):
                raise ProcessOwnershipError("Windows child job assignment failed")
        finally:
            self._kernel.CloseHandle(process)

    def spawn_project_python(
        self,
        *,
        project_root: Path,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        stdin: int,
        stdout: int,
        stderr: int | BinaryIO,
        creationflags: int,
        cleanup_timeout_seconds: float,
        native_executable: bool = False,
    ) -> WindowsOwnedProcess:
        """Assign a project interpreter or native executable to the Job before it can run."""

        with self._spawn_lock:
            if sys.platform != "win32" or self._handle is None:
                raise ProcessOwnershipError("Windows atomic job launch is unavailable")
            if self._spawn_reserved:
                raise ProcessOwnershipError("Windows Job already reserved for one child")
            self._spawn_reserved = True
            return _spawn_windows_project_python(
                self,
                project_root=project_root,
                argv=argv,
                cwd=cwd,
                env=env,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                creationflags=creationflags,
                cleanup_timeout_seconds=cleanup_timeout_seconds,
                native_executable=native_executable,
            )

    def reap_tree(
        self, process: WindowsOwnedProcess | None, *, seconds: float, poll_seconds: float
    ) -> None:
        """Stop and prove the entire retained Job empty before closing its handle."""

        if self._tree_reaped:
            self.close()
            return
        if self._handle is None:
            raise ProcessOwnershipError("Windows Job is unavailable for reaping proof")
        deadline = time.monotonic() + seconds
        self._retain_reap_processes()
        assert self._reap_handles is not None
        if self._active_processes():
            self.terminate()
        while self._active_processes():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProcessOwnershipError("Windows Job remains active after termination")
            time.sleep(bounded_wait(min(poll_seconds, remaining)))
        while self._reap_handles:
            handle = self._reap_handles[-1]
            remaining = max(0.0, deadline - time.monotonic())
            result = self._kernel.WaitForSingleObject(
                handle, _bounded_windows_wait_milliseconds(remaining)
            )
            if result != 0:
                raise ProcessOwnershipError("Windows Job member exit is unverified")
            if not self._kernel.CloseHandle(handle):
                raise ProcessOwnershipError("Windows Job member wait handle did not close")
            self._reap_handles.pop()
        if process is not None:
            process.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
        self._reap_failed_launch_root(deadline)
        self._tree_reaped = True
        self.close()

    def _reap_failed_launch_root(self, deadline: float) -> None:
        handle = getattr(self, "_failed_process_handle", None)
        if handle is None:
            return
        # Association can fail before ResumeThread. That suspended root still belongs to us.
        if not self._failed_process_in_job and self._kernel.WaitForSingleObject(handle, 0) != 0:
            self._kernel.TerminateProcess(handle, 1)
        remaining = max(0.0, deadline - time.monotonic())
        if self._kernel.WaitForSingleObject(handle, _bounded_windows_wait_milliseconds(remaining)):
            raise ProcessOwnershipError("Windows failed launch root exit is unverified")
        if not self._kernel.CloseHandle(handle):
            raise ProcessOwnershipError("Windows failed launch root handle did not close")
        self._failed_process_handle = None
        self._failed_cleanup_timeout_seconds = None

    def _retain_reap_processes(self) -> None:
        if self._reap_handles is not None:
            return
        from ctypes import wintypes

        # Seal admission before enumerating. A new child would exceed this zero limit.
        limits = self._limits_type()
        limits.BasicLimitInformation.LimitFlags = 0x2008  # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS.
        if not self._kernel.SetInformationJobObject(
            self._handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            raise ProcessOwnershipError("Windows Job could not seal process admission")
        handles: list[int] = []
        try:
            for pid in self.process_ids():
                # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE.
                handle = self._kernel.OpenProcess(0x00101000, False, pid)
                if not handle:
                    get_last_error = getattr(ctypes, "get_last_error", None)
                    if callable(get_last_error) and get_last_error() == 87:
                        continue
                    raise ProcessOwnershipError("Windows Job member wait handle is unavailable")
                handles.append(int(handle))
                associated = wintypes.BOOL()
                if (
                    not self._kernel.IsProcessInJob(handle, self._handle, ctypes.byref(associated))
                    or not associated.value
                ):
                    raise ProcessOwnershipError("Windows Job member identity changed")
        except BaseException:
            for handle in handles:
                self._kernel.CloseHandle(handle)
            raise
        self._reap_handles = handles

    def _active_processes(self) -> int:
        from ctypes import wintypes

        class BasicAccounting(ctypes.Structure):
            _fields_ = [
                ("TotalUserTime", ctypes.c_longlong),
                ("TotalKernelTime", ctypes.c_longlong),
                ("ThisPeriodTotalUserTime", ctypes.c_longlong),
                ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                ("TotalPageFaultCount", wintypes.DWORD),
                ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD),
                ("TotalTerminatedProcesses", wintypes.DWORD),
            ]

        accounting = BasicAccounting()
        if not self._kernel.QueryInformationJobObject(
            self._handle, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None
        ):
            raise ProcessOwnershipError("Windows Job active-process accounting failed")
        return int(accounting.ActiveProcesses)

    def terminate(self) -> None:
        if self._handle and not self._kernel.TerminateJobObject(self._handle, 1):
            raise ProcessOwnershipError("Windows owned job termination failed")

    def process_ids(self, *, max_processes: int = MAX_OWNED_PROCESSES) -> tuple[int, ...]:
        """Return the whole assigned process tree, including Windows venv proxies.

        One bounded query uses a fixed-capacity buffer. Overflow or API failure
        fails explicitly rather than reporting a misleading partial process list.
        """

        if type(max_processes) is not int or not 1 <= max_processes <= MAX_OWNED_PROCESSES:
            raise ValueError("Windows job process query bound is invalid")
        if self._handle is None:
            return ()
        from ctypes import wintypes

        class ProcessIdList(ctypes.Structure):
            _fields_ = [
                ("NumberOfAssignedProcesses", wintypes.DWORD),
                ("NumberOfProcessIdsInList", wintypes.DWORD),
                ("ProcessIdList", ctypes.c_size_t * max_processes),
            ]

        processes = ProcessIdList()
        returned_bytes = wintypes.DWORD()
        if not self._kernel.QueryInformationJobObject(
            self._handle,
            3,
            ctypes.byref(processes),
            ctypes.sizeof(processes),
            ctypes.byref(returned_bytes),
        ):
            get_last_error = getattr(ctypes, "get_last_error", None)
            if callable(get_last_error) and get_last_error() == 234:  # ERROR_MORE_DATA
                raise ProcessOwnershipError("Windows job process count exceeded its bound")
            raise ProcessOwnershipError("Windows job process enumeration failed")
        assigned = processes.NumberOfAssignedProcesses
        listed = processes.NumberOfProcessIdsInList
        if not 0 <= listed == assigned <= max_processes:
            raise ProcessOwnershipError("Windows job process enumeration returned invalid counts")
        result = tuple(int(processes.ProcessIdList[index]) for index in range(listed))
        if len(set(result)) != len(result) or any(not 0 < pid <= 0xFFFFFFFF for pid in result):
            raise ProcessOwnershipError(
                "Windows job process enumeration returned invalid identities"
            )
        return tuple(sorted(result))

    def close(self) -> None:
        failures: list[str] = []
        if self._handle:
            try:
                closed = bool(self._kernel.CloseHandle(self._handle))
            except Exception:
                closed = False
            if closed:
                self._handle = None
            else:
                failures.append("Windows owned job handle did not close")
        failed_handle = getattr(self, "_failed_process_handle", None)
        if failed_handle is not None:
            bound = self._failed_cleanup_timeout_seconds
            if bound is None:
                failures.append("Windows failed launch has no cleanup bound")
            else:
                try:
                    result = self._kernel.WaitForSingleObject(
                        failed_handle, _bounded_windows_wait_milliseconds(bound)
                    )
                except Exception:
                    result = 0xFFFFFFFF
                if result != 0:
                    failures.append("Windows failed launch remains unreaped")
                else:
                    try:
                        process_closed = bool(self._kernel.CloseHandle(failed_handle))
                    except Exception:
                        process_closed = False
                    if process_closed:
                        self._failed_process_handle = None
                        self._failed_cleanup_timeout_seconds = None
                    else:
                        failures.append("Windows failed-launch process handle did not close")
        thread_handle = getattr(self, "_failed_thread_handle", None)
        if thread_handle is not None:
            try:
                thread_closed = bool(self._kernel.CloseHandle(thread_handle))
            except Exception:
                thread_closed = False
            if thread_closed:
                self._failed_thread_handle = None
            else:
                failures.append("Windows failed-launch thread handle did not close")
        if failures:
            raise ProcessOwnershipError("; ".join(failures))


class WindowsOwnedProcess:
    """The process-handle and pipe subset used by the project Windows callers."""

    def __init__(
        self,
        job: WindowsJob,
        process_handle: int,
        pid: int,
        stdin: BinaryIO | None,
        stdout: BinaryIO | None,
        cleanup_timeout_seconds: float,
    ) -> None:
        self._job = job
        self._handle: int | None = process_handle
        self.pid = pid
        self.stdin = stdin
        self.stdout = stdout
        self.returncode: int | None = None
        self._cleanup_timeout_seconds = cleanup_timeout_seconds

    def _finish(self) -> int:
        from ctypes import wintypes

        handle = self._handle
        if handle is None:
            if self.returncode is None:
                raise ProcessOwnershipError("Windows owned process handle closed before reaping")
            return self.returncode
        code = wintypes.DWORD()
        if not self._job._kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise ProcessOwnershipError("Windows owned process exit status is unavailable")
        if not self._job._kernel.CloseHandle(handle):
            raise ProcessOwnershipError("Windows owned process handle did not close")
        self._handle = None
        self.returncode = ctypes.c_int32(code.value).value
        return self.returncode

    def poll(self) -> int | None:
        if self.returncode is not None:
            return self.returncode
        handle = self._handle
        if handle is None:
            raise ProcessOwnershipError("Windows owned process handle is closed")
        result = self._job._kernel.WaitForSingleObject(handle, 0)
        if result == 0:
            return self._finish()
        if result != 0x102:  # WAIT_TIMEOUT
            raise ProcessOwnershipError("Windows owned process wait failed")
        return None

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is not None:
            return self.returncode
        handle = self._handle
        if handle is None:
            raise ProcessOwnershipError("Windows owned process handle is closed")
        if timeout is None:
            milliseconds = 0xFFFFFFFF  # INFINITE; caller owns the deadline policy.
        elif isinstance(timeout, (int, float)) and math.isfinite(timeout) and timeout >= 0:
            milliseconds = _bounded_windows_wait_milliseconds(timeout)
        else:
            raise ValueError("Windows owned process timeout must be finite and nonnegative")
        result = self._job._kernel.WaitForSingleObject(handle, milliseconds)
        if result == 0x102:
            assert timeout is not None
            raise subprocess.TimeoutExpired(["<project-venv-python>"], timeout)
        if result != 0:
            raise ProcessOwnershipError("Windows owned process wait failed")
        return self._finish()

    def terminate(self) -> None:
        if self.poll() is None:
            self._job.terminate()

    def kill(self) -> None:
        self.terminate()

    def close(self) -> None:
        failures: list[str] = []
        interruption: BaseException | None = None

        def record(error: BaseException, message: str) -> None:
            nonlocal interruption
            failures.append(message)
            if not isinstance(error, Exception) and interruption is None:
                interruption = error

        deadline = time.monotonic() + self._cleanup_timeout_seconds
        tree_controlled = False
        try:
            try:
                running = self._handle is not None and self.poll() is None
            except BaseException as error:
                record(error, "process liveness query failed")
                running = self._handle is not None
            if running:
                try:
                    self._job.terminate()
                    tree_controlled = True
                except BaseException as error:
                    record(error, "Job termination failed")
                    try:
                        self._job.close()  # KILL_ON_JOB_CLOSE is the bounded fallback.
                        tree_controlled = True
                    except BaseException as fallback_error:
                        record(fallback_error, "Job kill-on-close fallback failed")
                try:
                    self.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
                except BaseException as error:
                    record(error, "owned process did not reap after Job termination")
                    if self._job._handle is not None:
                        try:
                            self._job.close()
                            tree_controlled = True
                        except BaseException as fallback_error:
                            record(fallback_error, "Job kill-on-close fallback failed")
                    if self._handle is not None and self.returncode is None:
                        try:
                            direct_terminated = bool(
                                self._job._kernel.TerminateProcess(self._handle, 1)
                            )
                        except BaseException as direct_error:
                            record(direct_error, "direct process termination failed")
                            direct_terminated = False
                        if not direct_terminated:
                            failures.append("direct process termination failed")
                    try:
                        self.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
                    except BaseException as retry_error:
                        record(retry_error, "owned process remains unreaped")
                if not tree_controlled:
                    failures.append("owned process tree termination is unconfirmed")
        finally:
            for stream in (self.stdin, self.stdout):
                if stream is not None and not stream.closed:
                    try:
                        stream.close()
                    except BaseException as error:
                        record(error, "owned process pipe did not close")
        if self._handle is not None and self.returncode is not None:
            try:
                process_closed = bool(self._job._kernel.CloseHandle(self._handle))
            except BaseException as error:
                record(error, "owned process handle did not close")
                process_closed = False
            if not process_closed:
                failures.append("owned process handle did not close")
            else:
                self._handle = None
        if self._handle is not None and self.returncode is None:
            failures.append("unreaped process handle retained for recovery")
        if interruption is not None:
            if failures:
                interruption.add_note(
                    "Windows owned process cleanup: " + "; ".join(dict.fromkeys(failures))
                )
            raise interruption.with_traceback(interruption.__traceback__)
        if failures:
            raise ProcessOwnershipError("; ".join(dict.fromkeys(failures)))


def _validate_windows_launch(
    project_root: Path,
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    creationflags: int,
    cleanup_timeout_seconds: float,
    *,
    native_executable: bool = False,
) -> tuple[Path, Path, str, str]:
    """Validate the project interpreter and bound all CreateProcess text inputs."""

    root = resolve_project_root(project_root)
    if (
        isinstance(argv, (str, bytes))
        or not argv
        or any(not isinstance(arg, str) or not arg or "\0" in arg for arg in argv)
    ):
        raise ValueError("Windows project Python arguments are invalid")
    if native_executable:
        executable = resolve_project_path(
            root, argv[0], approved_directories={"build", "models"}, require_exists=True
        )
        if not Path(argv[0]).is_absolute() or not executable.is_file():
            raise ProcessOwnershipError("Windows native executable is invalid")
    else:
        executable = _validated_windows_python(root, Path(argv[0]))
    working = resolve_project_path(root, cwd, allow_root=True, require_exists=True)
    if not working.is_dir():
        raise ValueError("Windows child working directory is invalid")
    if type(creationflags) is not int or creationflags & ~0x08000000:
        raise ValueError("Windows child creation flags are unsupported")
    if type(cleanup_timeout_seconds) not in (int, float) or not (
        math.isfinite(cleanup_timeout_seconds) and cleanup_timeout_seconds > 0
    ):
        raise ValueError("Windows child cleanup timeout must be finite and positive")
    command = subprocess.list2cmdline(list(argv))
    if len(command.encode("utf-16-le")) // 2 >= 32767:
        raise ValueError("Windows child command line exceeds its OS bound")
    if not isinstance(env, Mapping) or not env:
        raise ValueError("Windows child environment is invalid")
    pairs: list[tuple[str, str]] = []
    folded: set[str] = set()
    for key, value in env.items():
        pseudo_drive = (
            isinstance(key, str)
            and len(key) == 3
            and key[0] == "="
            and key[1].isascii()
            and key[1].isalpha()
            and key[2] == ":"
        )
        if (
            not isinstance(key, str)
            or not key
            or ("=" in key and not pseudo_drive)
            or "\0" in key
            or not isinstance(value, str)
            or "\0" in value
        ):
            raise ValueError("Windows child environment entry is invalid")
        identity = key.casefold()
        if identity in folded:
            raise ValueError("Windows child environment has duplicate case-folded keys")
        folded.add(identity)
        pairs.append((key, value))
    pairs.sort(key=lambda item: item[0].casefold())
    environment = "\0".join(f"{key}={value}" for key, value in pairs) + "\0\0"
    if len(environment.encode("utf-16-le")) // 2 >= 32767:
        raise ValueError("Windows child environment exceeds its OS bound")
    return executable, working, command, environment


def _validated_windows_python(root: Path, supplied: Path) -> Path:
    executable = resolve_project_path(root, ".venv/Scripts/python.exe", require_exists=True)
    configuration = resolve_project_path(root, ".venv/pyvenv.cfg", require_exists=True)
    if not executable.is_file() or not configuration.is_file():
        raise ProcessOwnershipError("Windows project Python environment is incomplete")
    with configuration.open("r", encoding="utf-8") as handle:
        isolated = any(
            line.partition("=")[0].strip().casefold() == "include-system-site-packages"
            and line.partition("=")[2].strip().casefold() == "false"
            for line in handle
        )
    try:
        if (
            isolated
            and supplied.is_absolute()
            and resolve_project_path(
                root, supplied, approved_directories={".venv"}, require_exists=True
            ).samefile(executable)
        ):
            return executable
    except (ProjectPathError, OSError) as error:
        raise ProcessOwnershipError("Windows child must use the isolated project Python") from error
    raise ProcessOwnershipError("Windows child must use the isolated project Python")


def _windows_spawn_structures() -> tuple[type[ctypes.Structure], type[ctypes.Structure]]:
    from ctypes import wintypes

    class StartupInfo(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class StartupInfoEx(ctypes.Structure):
        _fields_ = [("StartupInfo", StartupInfo), ("lpAttributeList", ctypes.c_void_p)]

    class ProcessInformation(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    return StartupInfoEx, ProcessInformation


def _configure_windows_spawn_api(kernel: Any) -> None:
    """Bind exact Win32 signatures; an absent API is an unsupported platform."""

    from ctypes import wintypes

    signatures = {
        "InitializeProcThreadAttributeList": (
            [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)],
            wintypes.BOOL,
        ),
        "UpdateProcThreadAttribute": (
            [
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.c_size_t,
                ctypes.c_void_p,
                ctypes.c_size_t,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_size_t),
            ],
            wintypes.BOOL,
        ),
        "DeleteProcThreadAttributeList": ([ctypes.c_void_p], None),
        "CreateProcessW": (
            [
                wintypes.LPCWSTR,
                wintypes.LPWSTR,
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.BOOL,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.LPCWSTR,
                ctypes.c_void_p,
                ctypes.c_void_p,
            ],
            wintypes.BOOL,
        ),
        "IsProcessInJob": (
            [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)],
            wintypes.BOOL,
        ),
        "ResumeThread": ([wintypes.HANDLE], wintypes.DWORD),
        "TerminateProcess": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
        "WaitForSingleObject": ([wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
        "GetExitCodeProcess": ([wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
    }
    for name, (arguments, result) in signatures.items():
        try:
            function = getattr(kernel, name)
        except AttributeError as error:
            raise ProcessOwnershipError(f"Windows atomic job API {name} is unavailable") from error
        function.argtypes = arguments
        function.restype = result


def _rollback_failed_windows_spawn(
    job: WindowsJob,
    process_info: ctypes.Structure,
    cleanup_timeout_seconds: float,
) -> list[str]:
    """Kill the created tree and keep a handle on any unconfirmed survivor."""

    failures: list[str] = []
    kernel = job._kernel
    handle = int(process_info.hProcess)
    deadline = time.monotonic() + cleanup_timeout_seconds
    job._failed_process_handle = handle
    job._failed_cleanup_timeout_seconds = cleanup_timeout_seconds
    try:
        if not kernel.TerminateProcess(handle, 1):
            failures.append("rollback direct process termination failed")
    except Exception:
        failures.append("rollback direct process termination failed")
    try:
        if not job._handle or not kernel.TerminateJobObject(job._handle, 1):
            failures.append("rollback Job termination failed")
    except Exception:
        failures.append("rollback Job termination failed")
    if not getattr(job, "_retain_reap_handle", False):
        try:
            job.close()  # KILL_ON_JOB_CLOSE and bounded process reaping.
        except Exception:
            failures.append("rollback Job close or process reap failed")
    if job._failed_process_handle is not None:
        try:
            result = kernel.WaitForSingleObject(
                handle,
                _bounded_windows_wait_milliseconds(max(0.0, deadline - time.monotonic())),
            )
        except Exception:
            result = 0xFFFFFFFF
        if result == 0:
            try:
                closed = bool(kernel.CloseHandle(handle))
            except Exception:
                closed = False
            if closed:
                job._failed_process_handle = None
                job._failed_cleanup_timeout_seconds = None
            else:
                failures.append("rollback process handle did not close")
        else:
            failures.append("rollback process remains unreaped; recovery handle retained")
    if job._failed_process_handle is None:
        process_info.hProcess = None
    return failures


def _spawn_windows_project_python(
    job: WindowsJob,
    *,
    project_root: Path,
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    stdin: int,
    stdout: int,
    stderr: int | BinaryIO,
    creationflags: int,
    cleanup_timeout_seconds: float,
    native_executable: bool = False,
) -> WindowsOwnedProcess:
    # Not platform-guarded: CPU tests drive this path on Linux with a kernel double.
    import msvcrt
    from ctypes import wintypes

    executable, working, command, environment = _validate_windows_launch(
        project_root,
        argv,
        cwd,
        env,
        creationflags,
        cleanup_timeout_seconds,
        native_executable=native_executable,
    )
    if stdin not in (subprocess.PIPE, subprocess.DEVNULL) or stdout not in (
        subprocess.PIPE,
        subprocess.DEVNULL,
    ):
        raise ValueError("Windows child standard streams support PIPE or DEVNULL only")
    if isinstance(stderr, int):
        if stderr != subprocess.DEVNULL:
            raise ValueError("Windows child stderr supports a project log or DEVNULL only")
    else:
        log_path = resolve_project_path(project_root, Path(stderr.name), require_exists=True)
        if not log_path.is_file() or not stderr.writable():
            raise ValueError("Windows child stderr log is invalid")
    kernel = job._kernel
    _configure_windows_spawn_api(kernel)
    if job._handle is None:
        raise ProcessOwnershipError("Windows owned Job is closed")
    if job.process_ids():
        raise ProcessOwnershipError("Windows owned Job already contains a process")

    owned_fds: set[int] = set()
    child_fds: list[int] = []
    parent_stdin_fd: int | None = None
    parent_stdout_fd: int | None = None
    attribute_buffer: ctypes.Array[ctypes.c_char] | None = None
    attributes_ready = False
    process_info: ctypes.Structure | None = None
    spawned_result: WindowsOwnedProcess | None = None
    parent_streams: list[BinaryIO] = []
    created = False
    returned = False
    custody = getattr(job, "_retain_reap_handle", False)
    try:
        if stdin == subprocess.PIPE:
            child_stdin, parent_stdin_fd = os.pipe()
            owned_fds.update((child_stdin, parent_stdin_fd))
            os.set_inheritable(parent_stdin_fd, False)
        else:
            child_stdin = os.open(os.devnull, os.O_RDONLY)
            owned_fds.add(child_stdin)
        child_fds.append(child_stdin)
        if stdout == subprocess.PIPE:
            parent_stdout_fd, child_stdout = os.pipe()
            owned_fds.update((parent_stdout_fd, child_stdout))
            os.set_inheritable(parent_stdout_fd, False)
        else:
            child_stdout = os.open(os.devnull, os.O_WRONLY)
            owned_fds.add(child_stdout)
        child_fds.append(child_stdout)
        child_stderr = (
            os.open(os.devnull, os.O_WRONLY) if isinstance(stderr, int) else os.dup(stderr.fileno())
        )
        owned_fds.add(child_stderr)
        child_fds.append(child_stderr)
        for descriptor in child_fds:
            os.set_inheritable(descriptor, True)
        child_handles = [
            msvcrt.get_osfhandle(descriptor)  # type: ignore[attr-defined, unused-ignore]
            for descriptor in child_fds
        ]

        size = ctypes.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        if size.value == 0:
            raise ProcessOwnershipError("Windows job attribute-list sizing failed")
        attribute_buffer = ctypes.create_string_buffer(size.value)
        attribute_list = ctypes.cast(attribute_buffer, ctypes.c_void_p)
        if not kernel.InitializeProcThreadAttributeList(attribute_list, 2, 0, ctypes.byref(size)):
            raise ProcessOwnershipError("Windows job attribute-list initialization failed")
        attributes_ready = True
        job_handles = (wintypes.HANDLE * 1)(job._handle)
        std_handles = (wintypes.HANDLE * 3)(*child_handles)
        if not kernel.UpdateProcThreadAttribute(
            attribute_list,
            0,
            0x0002000D,  # PROC_THREAD_ATTRIBUTE_JOB_LIST: creation-time assignment.
            ctypes.cast(job_handles, ctypes.c_void_p),
            ctypes.sizeof(job_handles),
            None,
            None,
        ):
            raise ProcessOwnershipError("Windows creation-time Job-list policy failed")
        if not kernel.UpdateProcThreadAttribute(
            attribute_list,
            0,
            0x00020002,  # PROC_THREAD_ATTRIBUTE_HANDLE_LIST: only child std handles.
            ctypes.cast(std_handles, ctypes.c_void_p),
            ctypes.sizeof(std_handles),
            None,
            None,
        ):
            raise ProcessOwnershipError("Windows inherited-handle allowlist failed")
        startup_type, process_type = _windows_spawn_structures()
        startup = startup_type()
        startup.StartupInfo.cb = ctypes.sizeof(startup)
        startup.StartupInfo.dwFlags = 0x00000100  # STARTF_USESTDHANDLES
        startup.StartupInfo.hStdInput = child_handles[0]
        startup.StartupInfo.hStdOutput = child_handles[1]
        startup.StartupInfo.hStdError = child_handles[2]
        startup.lpAttributeList = attribute_list
        process_info = process_type()
        command_buffer = ctypes.create_unicode_buffer(command)
        environment_buffer = ctypes.create_unicode_buffer(environment)
        flags = creationflags | 0x00080000 | 0x00000400 | 0x00000004
        # EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED.
        if not kernel.CreateProcessW(
            str(executable),
            command_buffer,
            None,
            None,
            True,
            flags,
            ctypes.cast(environment_buffer, ctypes.c_void_p),
            str(working),
            ctypes.byref(startup),
            ctypes.byref(process_info),
        ):
            code = ctypes.get_last_error()  # type: ignore[attr-defined, unused-ignore]
            raise ProcessOwnershipError(f"Windows atomic child creation failed (OS error {code})")
        created = True
        associated = wintypes.BOOL()
        if (
            not kernel.IsProcessInJob(process_info.hProcess, job._handle, ctypes.byref(associated))
            or not associated.value
        ):
            raise ProcessOwnershipError("Windows child was not associated with its owned Job")
        if custody:
            job._failed_process_in_job = True
        if kernel.ResumeThread(process_info.hThread) != 1:
            raise ProcessOwnershipError("Windows owned child could not be resumed safely")
        if not kernel.CloseHandle(process_info.hThread):
            raise ProcessOwnershipError("Windows owned child thread handle did not close")
        process_info.hThread = None
        for descriptor in child_fds:
            os.close(descriptor)
            owned_fds.remove(descriptor)
        parent_stdin = None
        parent_stdout = None
        if parent_stdin_fd is not None:
            parent_stdin = os.fdopen(parent_stdin_fd, "wb", buffering=0)
            parent_streams.append(parent_stdin)
            owned_fds.remove(parent_stdin_fd)
        if parent_stdout_fd is not None:
            parent_stdout = os.fdopen(parent_stdout_fd, "rb", buffering=0)
            parent_streams.append(parent_stdout)
            owned_fds.remove(parent_stdout_fd)
        result = WindowsOwnedProcess(
            job,
            int(process_info.hProcess),
            int(process_info.dwProcessId),
            parent_stdin,
            parent_stdout,
            cleanup_timeout_seconds,
        )
        spawned_result = result
        process_info.hProcess = None
        returned = True
        return result
    finally:
        primary_error = sys.exc_info()[1]
        cleanup_errors: list[str] = []
        interruption = (
            primary_error
            if primary_error is not None and not isinstance(primary_error, Exception)
            else None
        )

        def record(error: BaseException, message: str) -> None:
            nonlocal interruption
            cleanup_errors.append(message)
            if not isinstance(error, Exception) and interruption is None:
                interruption = error

        if attributes_ready and attribute_buffer is not None:
            try:
                kernel.DeleteProcThreadAttributeList(ctypes.cast(attribute_buffer, ctypes.c_void_p))
            except BaseException as error:
                record(error, "Windows child attribute list did not release")
        if created and not returned and process_info is not None:
            if custody:
                job._failed_process_handle = (
                    int(process_info.hProcess) if spawned_result is None else spawned_result._handle
                )
                if spawned_result is not None:
                    spawned_result._handle = None
                process_info.hProcess = None
            else:
                try:
                    cleanup_errors.extend(
                        _rollback_failed_windows_spawn(job, process_info, cleanup_timeout_seconds)
                    )
                except BaseException as error:
                    record(error, "Windows child rollback failed unexpectedly")
                    if process_info.hProcess:
                        job._failed_process_handle = int(process_info.hProcess)
                        job._failed_cleanup_timeout_seconds = cleanup_timeout_seconds
                        try:
                            if not kernel.TerminateProcess(process_info.hProcess, 1):
                                cleanup_errors.append("Windows child fallback termination failed")
                        except BaseException as fallback_error:
                            record(fallback_error, "Windows child fallback termination failed")
                        try:
                            job.close()
                        except BaseException as fallback_error:
                            record(fallback_error, "Windows child fallback Job close failed")
                        if job._failed_process_handle is None:
                            process_info.hProcess = None
        if process_info is not None:
            if process_info.hThread:
                try:
                    thread_closed = bool(kernel.CloseHandle(process_info.hThread))
                except BaseException as error:
                    record(error, "Windows child thread handle did not close")
                    thread_closed = False
                if not thread_closed:
                    job._failed_thread_handle = int(process_info.hThread)
                    cleanup_errors.append("Windows child thread handle did not close")
                process_info.hThread = None
            if process_info.hProcess:
                retained = getattr(job, "_failed_process_handle", None)
                if retained == int(process_info.hProcess):
                    cleanup_errors.append("Windows child process handle retained for recovery")
                else:
                    try:
                        process_closed = bool(kernel.CloseHandle(process_info.hProcess))
                    except BaseException as error:
                        record(error, "Windows child process handle did not close")
                        process_closed = False
                    if not process_closed:
                        job._failed_process_handle = int(process_info.hProcess)
                        job._failed_cleanup_timeout_seconds = cleanup_timeout_seconds
                        cleanup_errors.append("Windows child process handle did not close")
        for descriptor in owned_fds:
            try:
                os.close(descriptor)
            except BaseException as error:
                record(error, "Windows child temporary descriptor did not close")
        if not returned or (custody and cleanup_errors):
            for stream in parent_streams:
                try:
                    stream.close()
                except BaseException as error:
                    record(error, "Windows child parent pipe did not close")
        if cleanup_errors and returned and spawned_result is not None:
            if not custody:
                try:
                    spawned_result.close()
                except BaseException as error:
                    record(error, "Windows returned child cleanup failed")
            if spawned_result._handle is not None:
                job._failed_process_handle = spawned_result._handle
                job._failed_cleanup_timeout_seconds = cleanup_timeout_seconds
                spawned_result._handle = None
                cleanup_errors.append("Windows returned child process handle retained")
            if not custody:
                try:
                    job.close()
                except BaseException as error:
                    record(error, "Windows returned child Job cleanup failed")
        if interruption is not None:
            if cleanup_errors:
                interruption.add_note(
                    "Windows atomic launch cleanup: " + "; ".join(dict.fromkeys(cleanup_errors))
                )
            raise interruption.with_traceback(interruption.__traceback__)
        if cleanup_errors:
            detail = "; ".join(dict.fromkeys(cleanup_errors))
            raise ProcessOwnershipError(
                f"Windows atomic launch cleanup failed: {detail}"
            ) from primary_error
