"""Host-owned containment and a bounded zero-members barrier before ACL reset.

Win32 ABI/wire declarations follow Job Objects (PM finish brief): an unnamed,
non-inheritable kill-on-close job owns native startup before its primary thread
runs. POSIX admission remains unsupported for complete descendant attestation.
Kernel behavior requires PM host qualification; unit tests inject platform layers.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
PLATFORM = sys.platform  # Receipt metadata.

# Win32 ABI constants/types, independent of ctypes.c_ulong's POSIX width.
DWORD = ctypes.c_uint32
HANDLE = ctypes.c_void_p
SIZE_T = ctypes.c_size_t
JOB_LIMIT_INFORMATION = 9
JOB_ACCOUNTING_INFORMATION = 1
KILL_ON_JOB_CLOSE = 0x2000
FORCED_EXIT = 1
GO = b"\x01"
CREATE_SUSPENDED = 0x00000004
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DETACHED_PROCESS = 0x00000008
SNAP_THREADS = 0x00000004
THREAD_RESUME_AND_QUERY = 0x00000802
NO_MORE_FILES = 18
ERROR_INVALID_PARAMETER = 87  # Win32 wire code: OpenProcess on a pid that no longer exists.
ERROR_MORE_DATA = 234  # Win32 wire code: the process-id list buffer was too small.
WAIT_TIMEOUT = 258
JOB_COMPLETION_INFORMATION = 7
COMPLETION_KEY = 1  # Protocol: one private completion port, one owned job/consumer.
MAX_FINITE_WAIT = 0xFFFFFFFE  # DWORD protocol bound; INFINITE is never a deadline.
JOB_PROCESS_LIST = 3
PROCESS_WITNESS_ACCESS = 0x00101000  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION.
STOP_COMPLETION_KEY = 2  # Private port control packet, distinct from job notifications.
WINDOWS_PID_MAX = (1 << 32) - 1  # DWORD.
POSIX_PID_MAX = (1 << 31) - 1  # Signed pid_t on supported POSIX hosts.
# Polling granularity of the natural-exit settle: it adds at most settle/SETTLE_POLL_STEPS of latency, never changes
# the outcome (safety-bound: a member present at the end of the settle is still a leak).
SETTLE_POLL_STEPS = 10
# Native adapter bindings are Any because Windows type stubs omit POSIX APIs.
# Tests replace these module-local bindings, never the process-global os module.
POSIX_OS: Any = os
POSIX_SIGNALS: Any = signal


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", DWORD),
        ("MinimumWorkingSetSize", SIZE_T),
        ("MaximumWorkingSetSize", SIZE_T),
        ("ActiveProcessLimit", DWORD),
        ("Affinity", SIZE_T),
        ("PriorityClass", DWORD),
        ("SchedulingClass", DWORD),
    ]


class IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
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
        ("ProcessMemoryLimit", SIZE_T),
        ("JobMemoryLimit", SIZE_T),
        ("PeakProcessMemoryUsed", SIZE_T),
        ("PeakJobMemoryUsed", SIZE_T),
    ]


class Accounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", DWORD),
        ("TotalProcesses", DWORD),
        ("ActiveProcesses", DWORD),
        ("TotalTerminatedProcesses", DWORD),
    ]


class TreeError(RuntimeError):
    """Containment or complete exit could not be established."""


class ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("size", DWORD),
        ("usage", DWORD),
        ("tid", DWORD),
        ("pid", DWORD),
        ("priority", ctypes.c_int32),
        ("delta", ctypes.c_int32),
        ("flags", DWORD),
    ]


class CompletionPort(ctypes.Structure):
    _fields_ = [("key", HANDLE), ("port", HANDLE)]


class FileTime(ctypes.Structure):
    _fields_ = [("low", DWORD), ("high", DWORD)]


def spawn_flags() -> Any:
    """spawn_flags.py next to this module (decision 756), loaded by path like the other sibling modules."""
    module = sys.modules.get("spawn_flags")
    if module is None:
        path = Path(__file__).resolve().with_name("spawn_flags.py")
        spec = importlib.util.spec_from_file_location("spawn_flags", path)
        if spec is None or spec.loader is None:
            raise TreeError("cannot load spawn_flags.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["spawn_flags"] = module
        spec.loader.exec_module(module)
    return module


def suspended_options(options: dict[str, Any]) -> dict[str, Any]:
    """Every owned Windows spawn passes here: suspended until the job owns it, and without a console window
    (decision 756). The hidden console host that Windows starts for a windowless child joins the job and stays a
    member for about 16 ms after the child exits (measured), which is why `finish()` settles a natural exit."""
    flags = options.get("creationflags", 0)
    if flags & (CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS):
        raise TreeError("owned process cannot break away or detach")
    flags = windowless_options({**options, "creationflags": flags})["creationflags"]
    return {**options, "creationflags": flags | CREATE_SUSPENDED, "start_new_session": False}


def windowless_options(options: dict[str, Any]) -> dict[str, Any]:
    """`options` with CREATE_NO_WINDOW ORed into creationflags (decision 756)."""
    try:
        flags = spawn_flags().windows_no_window(options.get("creationflags", 0), windows=True)
    except (
        ValueError
    ) as exc:  # CREATE_NEW_CONSOLE (or a malformed value) contradicts the no-window policy
        raise TreeError(str(exc)) from exc
    return {**options, "creationflags": flags}


class WindowsJob:
    def __init__(self, kernel: Any = None):
        if kernel is None:
            if not NATIVE_WINDOWS:
                raise TreeError("Windows job API requires Windows")
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel = kernel
        self.members: dict[tuple[int, int], Any] = {}
        self.condition = threading.Condition(threading.RLock())
        self.changed = threading.Event()
        self.monitor: Any = None
        self.monitor_error: BaseException | None = None
        self.stop_requested = False
        declarations = {
            "CreateJobObjectW": ([ctypes.c_void_p, ctypes.c_wchar_p], HANDLE),
            "SetInformationJobObject": (
                [HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD],
                ctypes.c_int32,
            ),
            "AssignProcessToJobObject": ([HANDLE, HANDLE], ctypes.c_int32),
            "QueryInformationJobObject": (
                [HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD, ctypes.POINTER(DWORD)],
                ctypes.c_int32,
            ),
            "TerminateJobObject": ([HANDLE, ctypes.c_uint32], ctypes.c_int32),
            "CloseHandle": ([HANDLE], ctypes.c_int32),
            "CreateToolhelp32Snapshot": ([DWORD, DWORD], HANDLE),
            "Thread32First": ([HANDLE, ctypes.POINTER(ThreadEntry)], ctypes.c_int32),
            "Thread32Next": ([HANDLE, ctypes.POINTER(ThreadEntry)], ctypes.c_int32),
            "OpenThread": ([DWORD, ctypes.c_int32, DWORD], HANDLE),
            "GetProcessIdOfThread": ([HANDLE], DWORD),
            "ResumeThread": ([HANDLE], DWORD),
            "IsProcessInJob": ([HANDLE, HANDLE, ctypes.POINTER(ctypes.c_int32)], ctypes.c_int32),
            "CreateIoCompletionPort": ([HANDLE, HANDLE, SIZE_T, DWORD], HANDLE),
            "GetQueuedCompletionStatus": (
                [
                    HANDLE,
                    ctypes.POINTER(DWORD),
                    ctypes.POINTER(SIZE_T),
                    ctypes.POINTER(HANDLE),
                    DWORD,
                ],
                ctypes.c_int32,
            ),
            "GetLastError": ([], DWORD),
            "OpenProcess": ([DWORD, ctypes.c_int32, DWORD], HANDLE),
            "GetProcessId": ([HANDLE], DWORD),
            "GetProcessTimes": ([HANDLE, *([ctypes.POINTER(FileTime)] * 4)], ctypes.c_int32),
            "WaitForSingleObject": ([HANDLE, DWORD], DWORD),
            "PostQueuedCompletionStatus": ([HANDLE, DWORD, SIZE_T, HANDLE], ctypes.c_int32),
        }
        for name, (args, result) in declarations.items():
            function = getattr(kernel, name)
            function.argtypes, function.restype = args, result
        self.handle = kernel.CreateJobObjectW(None, None)
        self.port = None
        if not self.handle:
            raise TreeError("CreateJobObjectW failed")
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(
            self.handle, JOB_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise TreeError("SetInformationJobObject failed")
        self.port = kernel.CreateIoCompletionPort(HANDLE(-1), None, 0, 1)
        if not self.port:
            self.close()
            raise TreeError("CreateIoCompletionPort failed")
        association = CompletionPort(COMPLETION_KEY, self.port)
        if not kernel.SetInformationJobObject(
            self.handle,
            JOB_COMPLETION_INFORMATION,
            ctypes.byref(association),
            ctypes.sizeof(association),
        ):
            self.close()
            raise TreeError("job completion-port association failed")

    def assign(self, process: Any) -> None:
        # CPython 3.12 Windows Popen retains its owned CreateProcess handle.
        if not self.kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise TreeError("AssignProcessToJobObject failed; gate remains closed")
        # Ownership is already effective; retain the suspended leader before callbacks.
        self.retain(process.pid, leader=True)
        self.monitor = threading.Thread(
            target=self.collect, name="owned-job-witnesses", daemon=True
        )
        self.monitor.start()

    def accounting(self) -> Accounting:
        info = Accounting()
        if not self.kernel.QueryInformationJobObject(
            self.handle, JOB_ACCOUNTING_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            raise TreeError("QueryInformationJobObject failed")
        return info

    def active(self) -> int:
        return int(self.accounting().ActiveProcesses)

    def retain(self, pid: int, *, leader: bool = False) -> None:
        """Bind an exit witness. Witnesses are identity evidence, not the exit authority.

        A snapshot pid may already be gone (reaped: OpenProcess fails with
        ERROR_INVALID_PARAMETER) or reused by a process outside the job; both are
        documented races of sampling the active list, so a snapshot skips them and
        kernel accounting still decides exit. The suspended leader stays strict.
        """
        if type(pid) is not int or not 0 < pid <= WINDOWS_PID_MAX:
            raise TreeError("invalid job member PID")
        with self.condition:
            if any(identity[0] == pid for identity in self.members):
                return  # Retained handles prevent reuse of these process identities.
            handle = self.kernel.OpenProcess(PROCESS_WITNESS_ACCESS, False, pid)
            if not handle:
                if not leader and self.kernel.GetLastError() == ERROR_INVALID_PARAMETER:
                    return
                raise TreeError("cannot retain job member exit witness")
            try:
                times = [FileTime() for _ in range(4)]
                member = ctypes.c_int32()
                if (
                    self.kernel.GetProcessId(handle) != pid
                    or not self.kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times))
                    or not self.kernel.IsProcessInJob(handle, self.handle, ctypes.byref(member))
                ):
                    raise TreeError("job member identity or membership could not be bound")
                if not member.value:
                    if leader:
                        raise TreeError("job member identity or membership could not be bound")
                    return  # Reused pid outside the job; `finally` closes the handle.
                created = (times[0].high << 32) | times[0].low
                self.members[(pid, created)] = handle
                handle = None
            finally:
                if handle and not self.kernel.CloseHandle(handle):
                    raise TreeError("unbound witness close failed")

    @contextlib.contextmanager
    def locked(self, deadline: float | None = None) -> Iterator[None]:
        # Only the collector uses an unbounded acquisition; teardown never does.
        timeout = -1 if deadline is None else max(0, deadline - time.monotonic())
        if not self.condition.acquire(timeout=timeout):
            raise TreeError("job witness lock exceeded exit deadline")
        try:
            yield
        finally:
            self.condition.release()

    def capture(self, deadline: float | None = None) -> None:
        """Take a complete current snapshot of the active list; it only adds witnesses.

        Members can join between sizing and the query. Only kernel evidence that
        more ids exist (ERROR_MORE_DATA, or more assigned than the buffer holds)
        regrows the buffer, geometrically, so the loop is bounded by the real
        member count and the Win32 buffer-length check. A successful list shorter
        than `assigned` while the buffer was large enough is a member counted but
        not listable (being created or torn down; host experiment, TREE-FIX task):
        the listed ids are retained and kernel accounting still decides exit. Any
        other failure, or more ids than assigned or than the buffer, stays fatal.
        """
        with self.locked(deadline):
            capacity = max(1, self.active(), len(self.members))
            while True:
                if capacity > (0xFFFFFFFF - 2 * ctypes.sizeof(DWORD)) // ctypes.sizeof(SIZE_T):
                    raise TreeError("job member list exceeds Win32 buffer length")

                class ProcessList(ctypes.Structure):
                    _fields_ = [
                        ("assigned", DWORD),
                        ("count", DWORD),
                        ("pids", SIZE_T * capacity),
                    ]

                info = ProcessList()
                if ctypes.sizeof(info) > 0xFFFFFFFF:
                    raise TreeError("job member list exceeds Win32 buffer length")
                ok = self.kernel.QueryInformationJobObject(
                    self.handle, JOB_PROCESS_LIST, ctypes.byref(info), ctypes.sizeof(info), None
                )
                error = 0 if ok else self.kernel.GetLastError()
                if ok and info.count <= info.assigned <= capacity:
                    break
                more = (not ok and error == ERROR_MORE_DATA) or (
                    ok and info.assigned > capacity and info.count <= capacity
                )
                if not more:
                    raise TreeError("incomplete job member snapshot")
                capacity = max(int(info.assigned), 2 * capacity)
            for pid in info.pids[: info.count]:
                self.retain(int(pid))

    def collect(self) -> None:
        """IOCP is a capture hint; a missing identity never becomes exit authority."""
        try:
            while True:
                code, key, value = DWORD(), SIZE_T(), HANDLE()
                if not self.kernel.GetQueuedCompletionStatus(
                    self.port,
                    ctypes.byref(code),
                    ctypes.byref(key),
                    ctypes.byref(value),
                    0xFFFFFFFF,
                ):
                    raise TreeError("job witness notification failed")
                if key.value == STOP_COMPLETION_KEY:
                    return
                if key.value != COMPLETION_KEY:
                    raise TreeError("foreign job completion key")
                self.capture()
                self.changed.set()
        except BaseException as exc:
            self.monitor_error = exc
            self.changed.set()

    def stop_monitor(self, deadline: float) -> None:
        if self.monitor is not None and self.monitor.is_alive():
            if not self.stop_requested:
                self.stop_requested = True
                if not self.kernel.PostQueuedCompletionStatus(
                    self.port, 0, STOP_COMPLETION_KEY, None
                ):
                    raise TreeError("cannot stop job witness collector")
            self.monitor.join(timeout=max(0, deadline - time.monotonic()))
            if self.monitor.is_alive():
                raise TreeError("job witness collector exceeded exit deadline")

    def wait_members(self, deadline: float) -> int:
        """Exit authority: kernel accounting of the still-held job, then every witness.

        The job handle is open, unnamed and non-inheritable, the job has no
        breakaway, so only this owner can add members; ActiveProcesses == 0 read
        through it proves no member (child, grandchild, nested job) is alive.
        Win32 lists only active members, so a child that starts and exits between
        two snapshots is counted in TotalProcesses but can never be witnessed:
        TotalProcesses may exceed the witness set, never fall below it.
        """
        self.stop_monitor(deadline)
        with self.locked(deadline):
            info = self.accounting()
            if self.monitor_error is not None:
                raise TreeError("job witness collection failed") from self.monitor_error
            if info.ActiveProcesses or int(info.TotalProcesses) < len(self.members):
                raise TreeError("job accounting cannot attest member exit")
            for (pid, created), handle in self.members.items():
                remaining = max(0, deadline - time.monotonic())
                result = self.kernel.WaitForSingleObject(
                    handle, min(MAX_FINITE_WAIT, math.ceil(remaining * 1000))
                )
                if result != 0:
                    raise TreeError(f"job member {pid}/{created} has no signaled exit witness")
            final = self.accounting()
            if final.ActiveProcesses or int(final.TotalProcesses) != int(info.TotalProcesses):
                raise TreeError("job membership changed after exit witnesses")
            return len(self.members)

    def resume(self, process: Any) -> None:
        """Release only the primary thread of a suspended, already owned process."""
        member = ctypes.c_int32()
        if (
            not self.kernel.IsProcessInJob(int(process._handle), self.handle, ctypes.byref(member))
            or not member.value
        ):
            raise TreeError("refusing resume outside the owned job")
        snapshot = self.kernel.CreateToolhelp32Snapshot(SNAP_THREADS, 0)
        if not snapshot or snapshot == HANDLE(-1).value:
            raise TreeError("thread snapshot failed; process remains suspended")
        candidates = []
        try:
            entry = ThreadEntry()
            entry.size = ctypes.sizeof(entry)
            found = self.kernel.Thread32First(snapshot, ctypes.byref(entry))
            while found:
                if entry.size < ThreadEntry.pid.offset + ctypes.sizeof(DWORD):
                    raise TreeError("truncated thread entry; process remains suspended")
                if entry.pid == process.pid:
                    candidates.append(int(entry.tid))
                entry.size = ctypes.sizeof(entry)
                found = self.kernel.Thread32Next(snapshot, ctypes.byref(entry))
            if self.kernel.GetLastError() != NO_MORE_FILES:
                raise TreeError("thread enumeration failed; process remains suspended")
        finally:
            if not self.kernel.CloseHandle(snapshot):
                raise TreeError("thread snapshot close failed")
        if len(candidates) != 1:
            raise TreeError("expected one suspended primary thread; refusing resume")
        thread = self.kernel.OpenThread(THREAD_RESUME_AND_QUERY, False, candidates[0])
        if not thread:
            raise TreeError("OpenThread failed; process remains suspended")
        try:
            if self.kernel.GetProcessIdOfThread(thread) != process.pid:
                raise TreeError("thread ownership changed; refusing resume")
            if self.kernel.ResumeThread(thread) != 1:
                raise TreeError("unexpected primary-thread suspend count")
        finally:
            if not self.kernel.CloseHandle(thread):
                raise TreeError("primary thread close failed")

    def drain(self, deadline: float) -> None:
        """Notifications wake the waiter; accounting plus member signals attest exit."""
        while True:
            # Event waits do not reacquire the collector's snapshot lock on timeout.
            self.changed.clear()
            if not self.active():
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.monitor_error is not None:
                raise TreeError("owned process tree still has members at exit deadline")
            self.changed.wait(remaining)
        self.wait_members(deadline)

    def terminate(self, deadline: float) -> None:
        try:
            self.capture(deadline)
        except BaseException as exc:
            self.monitor_error = exc
        if not self.kernel.TerminateJobObject(self.handle, FORCED_EXIT):
            raise TreeError("TerminateJobObject failed")

    def close(self) -> None:
        if self.monitor is not None and self.monitor.is_alive():
            raise TreeError("cannot close a job with a live witness collector")
        first_error: BaseException | None = None
        for identity, value in list(self.members.items()):
            try:
                if not self.kernel.CloseHandle(value):
                    raise TreeError("CloseHandle failed")
                del self.members[identity]
            except BaseException as exc:
                if first_error is None:
                    first_error = exc
        for name in ("handle", "port"):
            value = getattr(self, name)
            if value:
                try:
                    if not self.kernel.CloseHandle(value):
                        raise TreeError("CloseHandle failed")
                    setattr(self, name, None)
                except BaseException as exc:
                    if first_error is None:
                        first_error = exc
        if first_error is not None:
            raise first_error


class PosixGroup:
    def __init__(self, process: Any, identity_matches: Callable[[], bool]):
        self.process, self.pgid, self.identity_matches = process, process.pid, identity_matches
        self.closed = False

    def active(self) -> int:
        # An absent initial PGID is compatible with live escaped descendants.
        raise TreeError("unsupported: process-group presence cannot prove descendant exit")

    def terminate(self) -> None:
        # Never signal a reused PID/group after the owned leader has disappeared.
        if type(self.pgid) is not int or not 0 < self.pgid <= POSIX_PID_MAX:
            raise TreeError("invalid process-group identifier")
        if not self.identity_matches():
            raise TreeError("process-group leader identity cannot be matched")
        try:
            if POSIX_OS.getpgid(self.pgid) != self.pgid:
                raise TreeError("owned process-group identity changed")
            POSIX_OS.killpg(self.pgid, POSIX_SIGNALS.SIGKILL)
        except ProcessLookupError:
            return

    def close(self) -> None:
        self.closed = True  # Only the ownership token exists; no native handle.


# Unfinished exit proof or cleanup retains host ownership, receipt and lease.
# Kernel kill-on-close is a fallback, never evidence permitting an ACL reset.
PENDING: dict[str, Any] = {}


def wait_empty(
    group: Any,
    deadline: float,
    poll_milliseconds: int,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    *,
    sample: Callable[[], int] | None = None,
) -> int:
    active = group.active if sample is None else sample
    while True:
        if active() == 0:
            witnesses: int = group.wait_members(deadline)
            return witnesses
        remaining = deadline - clock()
        if remaining <= 0:
            raise TreeError("owned process tree still has members at exit deadline")
        sleep(min(poll_milliseconds / 1000, remaining))


def settle_members(
    group: Any,
    deadline: float,
    settle_milliseconds: int,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Job member count after a natural exit, once the hidden console host (decision 756) has had up to
    `settle_milliseconds` to leave the job. A member still present when the settle (or the exit deadline) ends is
    returned as is, so it is judged a leak exactly as without a settle."""
    settle = settle_milliseconds / 1000
    end = min(deadline, clock() + settle)
    while True:
        members = int(group.active())
        if members == 0:
            return 0
        remaining = end - clock()
        if remaining <= 0:
            return members
        sleep(min(settle / SETTLE_POLL_STEPS, remaining))


class OwnedTree:
    def __init__(
        self,
        worker: dict[str, Any],
        owner_dir: Path,
        python: Path,
        wrapper: Path,
        identity_matches: Callable[[int, float | None], bool],
        *,
        platform: str | None = None,
        job_factory: Callable[[], Any] = WindowsJob,
    ):
        self.worker, self.owner_dir = worker, owner_dir
        self.python, self.wrapper = python, wrapper
        self.identity_matches = identity_matches
        self.platform = PLATFORM if platform is None else platform
        self.native_windows = NATIVE_WINDOWS if platform is None else platform == "win32"
        self.job_factory = job_factory
        self.proc: Any = None
        self.group: Any = None
        self.created: float | None = None
        self.assigned = False
        self.released = False
        self.resumed = False
        self.empty = False  # Cleanup authority, including handles and receipt, is complete.
        self.exit_verified = False  # Process-exit fact survives a later cleanup failure.
        self.exit_error: BaseException | None = None
        self.receipt = owner_dir / (uuid.uuid4().hex + ".tree-owner.json")

    def record(self, state: str) -> None:
        self.owner_dir.mkdir(parents=True, exist_ok=True)
        body = {
            "schema": "agy-tree-owner/1",
            "host_pid": os.getpid(),
            "worker": self.worker["session_id"],
            "pid": self.proc.pid if self.proc is not None else None,
            "created": self.created,
            "platform": self.platform,
            "state": state,
            "process_exit_verified": self.exit_verified,
            "stop_error": self.worker.get("tree_stop_error"),
        }
        self.receipt.write_text(json.dumps(body, allow_nan=False), encoding="utf8", newline="\n")

    def wrapped(self, command: list[str]) -> list[str]:
        """The argv the host really passes to CreateProcess; -S keeps wrapper startup isolated and
        suspension also covers the venv launcher. Launch preflights measure this exact list."""
        return [str(self.python), "-B", "-I", "-S", str(self.wrapper), "--", *command]

    def start(
        self,
        command: list[str],
        options: dict[str, Any],
        on_spawn: Callable[[Any, Path], float | None],
        popen: Callable[..., Any] = subprocess.Popen,
        *,
        cleanup_timeout_seconds: float,
    ) -> None:
        command = self.wrapped(command)
        options = {
            **options,
            "stdin": subprocess.PIPE,
            "start_new_session": False,
        }
        self.start_direct(
            command, options, on_spawn, popen=popen, cleanup_timeout_seconds=cleanup_timeout_seconds
        )
        try:
            self.released = False  # Native startup is owned; the worker's GO gate is still closed.
            if self.proc.stdin.write(GO) != len(GO):
                raise TreeError("wrapper gate byte was not written completely")
            self.proc.stdin.flush()
            self.released = True
            self.proc.stdin.close()
            self.record("running")
        except BaseException:
            self.finish(cleanup_timeout_seconds, None, False)
            raise

    def start_direct(
        self,
        command: list[str],
        options: dict[str, Any],
        on_spawn: Callable[[Any, Path], float | None],
        popen: Callable[..., Any] = subprocess.Popen,
        *,
        cleanup_timeout_seconds: float,
    ) -> None:
        if not self.native_windows:
            raise TreeError("unsupported: a qualified kernel-backed descendant owner is required")
        if (
            type(cleanup_timeout_seconds) not in (int, float)
            or not math.isfinite(cleanup_timeout_seconds)
            or cleanup_timeout_seconds <= 0
        ):
            raise ValueError("owned startup cleanup requires a finite positive timeout")
        options = suspended_options(options)
        self.group = self.job_factory()
        self.worker["_owned_process_exit"] = False
        try:
            self.proc = popen(command, **options)
            self.group.assign(self.proc)  # No callback, receipt or I/O in the unowned gap.
            self.assigned = True
            self.created = on_spawn(self.proc, self.receipt)
            self.record("assigned")
            self.group.resume(self.proc)
            self.resumed = True
            self.released = True
            self.record("running")
        except BaseException:
            self.finish(cleanup_timeout_seconds, None, False)
            raise

    def finish(
        self,
        timeout_seconds: float,
        poll_milliseconds: int | None,
        natural_exit: bool,
        settle_milliseconds: int | None = None,
    ) -> bool:
        """Prove exit and finish cleanup; report descendants outliving a normal parent.

        A natural exit on Windows requires `settle_milliseconds` (a validated profile value, no default): the leak
        snapshot waits up to that long for the job to empty before a member counts as an outliving descendant."""
        if self.exit_error is not None:
            raise TreeError(
                "previous owned-tree exit proof failed; ownership retained"
            ) from self.exit_error
        if self.empty:
            return False
        if not self.native_windows:
            if self.proc is None:
                self.empty = True  # Refused before spawn, not a group-emptiness inference.
                self.exit_verified = True
                self.worker["_owned_process_exit"] = True
            else:
                pending = str(self.receipt)
                PENDING[pending] = self
                self.worker.update(
                    _owned_process_exit=False, tree_unverified=True, tree_owner=pending
                )
                self.record("exit-unverified")
            raise TreeError("unsupported: Linux group emptiness never establishes descendant exit")
        deadline = time.monotonic() + timeout_seconds
        pending = str(self.receipt)
        PENDING[pending] = self
        termination_attempted = False
        observation: dict[str, Any] | None = None

        def active() -> int:
            # A live sample only attests the cutoff if the query started at or after it.
            sampled = time.monotonic_ns() if observation is not None else None
            count: int = self.group.active()
            if observation is not None and count > 0:
                observation["last_live"] = {"mono_ns": sampled, "active_processes": count}
            return count

        try:
            stop_context = self.worker.get("_probe_exit_stop")
            if (
                callable(stop_context)
                and self.assigned
                and self.released
                and self.proc is not None
                and self.group is not None
                and poll_milliseconds is not None
            ):
                stop = stop_context()
                if stop is not None:
                    observation = {
                        **stop,
                        "session_id": self.worker["session_id"],
                        "proof": None,
                        "last_live": None,
                        "error": False,
                    }
                    self.worker["_native_exit_observation"] = observation
            if self.proc is not None and self.proc.stdin is not None and not self.proc.stdin.closed:
                self.proc.stdin.close()
            if self.proc is not None and not self.assigned:
                # CREATE_SUSPENDED prevents even native launcher descendants.
                self.proc.kill()
            if natural_exit and (type(settle_milliseconds) is not int or settle_milliseconds <= 0):
                raise TreeError("a natural exit needs a positive integer settle_milliseconds")
            remaining_members = active() if self.group is not None else 0
            if natural_exit and remaining_members and self.assigned and settle_milliseconds:
                remaining_members = settle_members(self.group, deadline, settle_milliseconds)
            if (
                self.group is not None
                and remaining_members
                and self.assigned
                and (self.native_windows or not natural_exit)
            ):
                termination_attempted = True
                self.group.terminate(deadline)
            if self.proc is not None:
                self.proc.wait(timeout=max(0, deadline - time.monotonic()))
            # Recheck after reaping: no parent-only success or stale snapshot.
            if self.group is not None:
                if poll_milliseconds is None:
                    self.group.drain(deadline)
                elif observation is None:
                    wait_empty(self.group, deadline, poll_milliseconds)
                else:
                    witnesses = wait_empty(self.group, deadline, poll_milliseconds, sample=active)
                    observation["proof"] = {
                        "mono_ns": time.monotonic_ns(),
                        "active_processes": 0,
                        "leader_reaped": True,
                        "signaled_members": witnesses,
                    }
            self.exit_verified = True
            if self.group is not None:
                self.group.close()
            self.record("closed")
            self.receipt.unlink()
            PENDING.pop(pending)
            self.empty = True
            # This historical marker grants cleanup/release authority to callers.
            self.worker["_owned_process_exit"] = True
            return bool(natural_exit and remaining_members)
        except BaseException as exit_error:
            self.exit_error = exit_error
            if observation is not None and not self.exit_verified:
                observation["error"] = True
                # A leader wait or member barrier can fail while the Job still has live work.
                # A last owned query can establish a survivor, but never an exit proof.
                with contextlib.suppress(Exception):
                    active()
            self.worker["_owned_process_exit"] = False
            self.worker["tree_stop_error"] = type(exit_error).__name__
            if (
                not self.exit_verified
                and self.group is not None
                and self.assigned
                and not termination_attempted
                and (self.native_windows or not natural_exit)
            ):
                # A failed accounting query still attempts to stop the owned set;
                # a best-effort stop is never evidence permitting an ACL reset.
                try:
                    self.group.terminate(deadline)
                except Exception as stop_error:
                    exit_error.add_note("secondary stop failure: " + type(stop_error).__name__)
            if self.group is not None:
                try:
                    self.group.stop_monitor(deadline)
                except BaseException as monitor_error:
                    exit_error.add_note(
                        "secondary collector failure: " + type(monitor_error).__name__
                    )
            self.worker["tree_unverified"] = True
            self.worker["tree_owner"] = pending
            try:
                self.record("close-failed" if self.exit_verified else "exit-unverified")
            except BaseException as record_error:
                exit_error.add_note("secondary receipt failure: " + type(record_error).__name__)
            raise


def factory(*args: Any, **kwargs: Any) -> OwnedTree:
    return OwnedTree(*args, **kwargs)


class CommandOwner:
    """Keep failed helper ownership alive for the same lease gate as worker trees."""

    def __init__(self, cwd: str):
        self.worker = {"cwd": cwd}
        self.empty = False
        self.exit_verified = False
        self.exit_error: BaseException | None = None
        self.group = WindowsJob()
        self.proc: Any = None
        self.assigned = False


def pending_for(cwd: Path) -> bool:
    """Unfinished owned cleanup retains every affected worktree's lease."""
    target = cwd.resolve()
    for owner in PENDING.values():
        authority = Path(owner.worker["cwd"]).resolve()
        if not owner.empty and (
            target == authority
            or (isinstance(owner, CommandOwner) and target.is_relative_to(authority))
        ):
            return True
    return False


def run(
    *popenargs: Any,
    input: Any = None,
    capture_output: bool = False,
    timeout: float | None = None,
    check: bool = False,
    **kwargs: Any,
) -> Any:
    """subprocess.run semantics with pre-execution ownership for Windows helpers.

    The existing per-call timeout also bounds cleanup; no new polling/default budget.
    POSIX retains the original runner semantics, not a descendant-exit attestation.
    """
    if not NATIVE_WINDOWS:
        return subprocess.run(
            *popenargs,
            input=input,
            capture_output=capture_output,
            timeout=timeout,
            check=check,
            **kwargs,
        )
    if (
        timeout is None
        or type(timeout) not in (int, float)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("owned native helper requires a finite positive timeout")
    if len(popenargs) != 1:
        raise ValueError("owned native helper requires one command")
    if input is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used")
        kwargs["stdin"] = subprocess.PIPE
    if capture_output:
        if kwargs.get("stdout") is not None or kwargs.get("stderr") is not None:
            raise ValueError("stdout/stderr and capture_output may not both be used")
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    options = suspended_options(windowless_options(kwargs))
    owner = CommandOwner(str(kwargs.get("cwd") or Path.cwd()))
    token = "native-helper/" + uuid.uuid4().hex
    PENDING[token] = owner
    communication_started, communication_complete = False, False
    try:
        owner.proc = subprocess.Popen(popenargs[0], **options)
        owner.group.assign(owner.proc)
        owner.assigned = True
        owner.group.resume(owner.proc)
        communication_started = True
        stdout, stderr = owner.proc.communicate(input, timeout=timeout)
        communication_complete = True
        result = subprocess.CompletedProcess(popenargs[0], owner.proc.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
    finally:
        deadline = time.monotonic() + timeout
        try:
            if owner.proc is not None and not owner.assigned:
                owner.proc.kill()  # CREATE_SUSPENDED makes this genuinely childless.
            if owner.assigned:
                # Even failed accounting cannot prevent the one stop attempt.
                owner.group.terminate(deadline)
            if owner.proc is not None:
                owner.proc.wait(timeout=max(0, deadline - time.monotonic()))
            owner.group.drain(deadline)
            owner.exit_verified = True
            first_error: BaseException | None = None
            if owner.proc is not None:
                if communication_started and not communication_complete:
                    # Join CPython's pipe readers after stopping every writer.
                    try:
                        owner.proc.communicate(timeout=max(0, deadline - time.monotonic()))
                    except BaseException as exc:
                        first_error = exc
                for name in ("stdin", "stdout", "stderr"):
                    stream = getattr(owner.proc, name, None)
                    if stream is not None:
                        try:
                            stream.close()
                        except BaseException as exc:
                            if first_error is None:
                                first_error = exc
            try:
                owner.group.close()
            except BaseException as exc:
                if first_error is None:
                    first_error = exc
            if first_error is not None:
                raise first_error
            PENDING.pop(token)
            owner.empty = True
        except BaseException as exit_error:
            owner.empty = False
            owner.exit_error = exit_error
            owner.worker["tree_stop_error"] = type(exit_error).__name__
            try:
                owner.group.stop_monitor(deadline)
            except BaseException as monitor_error:
                exit_error.add_note("secondary collector failure: " + type(monitor_error).__name__)
            raise  # Keep handles/ownership; no caller may attest descendant exit.
