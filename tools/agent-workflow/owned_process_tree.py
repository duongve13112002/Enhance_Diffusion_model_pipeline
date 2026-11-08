"""Host-owned containment and a bounded zero-members barrier before ACL reset.

Win32 ABI/wire declarations follow Job Objects (PM finish brief): an unnamed,
non-inheritable kill-on-close job owns native startup before its primary thread
runs. POSIX admission remains unsupported for complete descendant attestation.
Kernel behavior requires PM host qualification; unit tests inject platform layers.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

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
WAIT_TIMEOUT = 258
JOB_COMPLETION_INFORMATION = 7
COMPLETION_KEY = 1  # Protocol: one private completion port, one owned job/consumer.
MAX_FINITE_WAIT = 0xFFFFFFFE  # DWORD protocol bound; INFINITE is never a deadline.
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


def suspended_options(options: dict[str, Any]) -> dict[str, Any]:
    flags = options.get("creationflags", 0)
    if flags & (CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS):
        raise TreeError("owned process cannot break away or detach")
    return {**options, "creationflags": flags | CREATE_SUSPENDED, "start_new_session": False}


class WindowsJob:
    def __init__(self, kernel: Any = None):
        if kernel is None:
            if sys.platform != "win32":
                raise TreeError("Windows job API requires Windows")
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel = kernel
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

    def active(self) -> int:
        info = Accounting()
        if not self.kernel.QueryInformationJobObject(
            self.handle, JOB_ACCOUNTING_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            raise TreeError("QueryInformationJobObject failed")
        return int(info.ActiveProcesses)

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
        """Kernel notifications wake the waiter; only zero accounting proves exit."""
        while self.active():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TreeError("owned process tree still has members at exit deadline")
            code, key, value = DWORD(), SIZE_T(), HANDLE()
            ok = self.kernel.GetQueuedCompletionStatus(
                self.port,
                ctypes.byref(code),
                ctypes.byref(key),
                ctypes.byref(value),
                min(MAX_FINITE_WAIT, max(1, math.ceil(remaining * 1000))),
            )
            error = self.kernel.GetLastError()
            if not ok and error != WAIT_TIMEOUT:
                raise TreeError("job completion wait failed")
            if ok and key.value != COMPLETION_KEY:
                raise TreeError("foreign job completion key")
            # Notifications can be missed; recheck even when the wait times out.

    def terminate(self) -> None:
        if not self.kernel.TerminateJobObject(self.handle, FORCED_EXIT):
            raise TreeError("TerminateJobObject failed")

    def close(self) -> None:
        failed = False
        for name in ("handle", "port"):
            value = getattr(self, name)
            if value:
                if self.kernel.CloseHandle(value):
                    setattr(self, name, None)
                else:
                    failed = True
        if failed:
            raise TreeError("CloseHandle failed")


class PosixGroup:
    def __init__(self, process: Any, identity_matches: Callable[[], bool]):
        self.process, self.pgid, self.identity_matches = process, process.pid, identity_matches
        self.closed = False

    def active(self) -> int:
        # An absent initial PGID is compatible with live escaped descendants.
        raise TreeError("unsupported: process-group presence cannot prove descendant exit")

    def terminate(self) -> None:
        # Never signal a reused PID/group after the owned leader has disappeared.
        if not self.identity_matches():
            raise TreeError("process-group leader identity cannot be matched")
        try:
            if POSIX_OS.getpgid(self.process.pid) != self.pgid:
                raise TreeError("owned process-group identity changed")
            POSIX_OS.killpg(self.pgid, POSIX_SIGNALS.SIGKILL)
        except ProcessLookupError:
            return

    def close(self) -> None:
        self.closed = True  # Only the ownership token exists; no native handle.


# An unverified tree's job handle remains host-owned until launcher exit. The
# durable receipt and worktree lease survive; kernel kill-on-close is a fallback,
# never evidence permitting an ACL reset.
PENDING: dict[str, Any] = {}


def wait_empty(
    group: Any,
    deadline: float,
    poll_milliseconds: int,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    while True:
        if group.active() == 0:
            return
        remaining = deadline - clock()
        if remaining <= 0:
            raise TreeError("owned process tree still has members at exit deadline")
        sleep(min(poll_milliseconds / 1000, remaining))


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
        self.platform = sys.platform if platform is None else platform
        self.job_factory = job_factory
        self.proc: Any = None
        self.group: Any = None
        self.created: float | None = None
        self.assigned = False
        self.released = False
        self.resumed = False
        self.empty = False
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
            "stop_error": self.worker.get("tree_stop_error"),
        }
        self.receipt.write_text(json.dumps(body, allow_nan=False), encoding="utf8", newline="\n")

    def start(
        self,
        command: list[str],
        options: dict[str, Any],
        on_spawn: Callable[[Any, Path], float | None],
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        # -S keeps wrapper startup isolated; suspension also covers the venv launcher.
        command = [str(self.python), "-B", "-I", "-S", str(self.wrapper), "--", *command]
        options = {
            **options,
            "stdin": subprocess.PIPE,
            "start_new_session": False,
        }
        self.start_direct(command, options, on_spawn, popen=popen)
        self.released = False  # Native startup is owned; the worker's GO gate is still closed.
        if self.proc.stdin.write(GO) != len(GO):
            raise TreeError("wrapper gate byte was not written completely")
        self.proc.stdin.flush()
        self.released = True
        self.proc.stdin.close()
        self.record("running")

    def start_direct(
        self,
        command: list[str],
        options: dict[str, Any],
        on_spawn: Callable[[Any, Path], float | None],
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        if self.platform != "win32":
            raise TreeError("unsupported: a qualified kernel-backed descendant owner is required")
        options = suspended_options(options)
        self.group = self.job_factory()
        self.worker["_owned_process_exit"] = False
        self.proc = popen(command, **options)
        self.record("suspended")
        self.created = on_spawn(self.proc, self.receipt)
        self.group.assign(self.proc)
        self.assigned = True
        self.record("assigned")
        self.group.resume(self.proc)
        self.resumed = True
        self.released = True
        self.record("running")

    def finish(
        self, timeout_seconds: float, poll_milliseconds: int | None, natural_exit: bool
    ) -> bool:
        """Reap all owned members; return whether descendants outlived a normal parent."""
        if self.platform != "win32":
            if self.proc is None:
                self.empty = True  # Refused before spawn, not a group-emptiness inference.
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
        try:
            if self.proc is not None and self.proc.stdin is not None and not self.proc.stdin.closed:
                self.proc.stdin.close()
            if self.proc is not None and not self.assigned:
                # CREATE_SUSPENDED prevents even native launcher descendants.
                self.proc.kill()
            remaining_members = self.group.active() if self.group is not None else 0
            if (
                self.group is not None
                and remaining_members
                and self.assigned
                and (self.platform == "win32" or not natural_exit)
            ):
                termination_attempted = True
                self.group.terminate()
            if self.proc is not None:
                self.proc.wait(timeout=max(0, deadline - time.monotonic()))
            # Recheck after reaping: no parent-only success or stale snapshot.
            if self.group is not None:
                if poll_milliseconds is None:
                    self.group.drain(deadline)
                else:
                    wait_empty(self.group, deadline, poll_milliseconds)
            self.empty = True
            self.worker["_owned_process_exit"] = True
            if self.group is not None:
                self.group.close()
            self.record("closed")
            self.receipt.unlink()
            PENDING.pop(pending)
            return bool(natural_exit and remaining_members)
        except BaseException:
            if (
                not self.empty
                and self.group is not None
                and self.assigned
                and not termination_attempted
                and (self.platform == "win32" or not natural_exit)
            ):
                # A failed accounting query still attempts to stop the owned set;
                # a best-effort stop is never evidence permitting an ACL reset.
                try:
                    self.group.terminate()
                except Exception as stop_error:
                    self.worker["tree_stop_error"] = type(stop_error).__name__
            self.worker["tree_unverified"] = not self.empty
            self.worker["tree_owner"] = pending
            self.record("exit-unverified" if not self.empty else "close-failed")
            raise


def factory(*args: Any, **kwargs: Any) -> OwnedTree:
    return OwnedTree(*args, **kwargs)


class CommandOwner:
    """Keep failed helper ownership alive for the same lease gate as worker trees."""

    def __init__(self, cwd: str):
        self.worker = {"cwd": cwd}
        self.empty = False
        self.group = WindowsJob()
        self.proc: Any = None
        self.assigned = False


def pending_for(cwd: Path) -> bool:
    """Unknown helper authority retains every affected worktree's lease."""
    target = cwd.resolve()
    for owner in PENDING.values():
        authority = Path(owner.worker["cwd"]).resolve()
        if not owner.empty and (
            target == authority
            or isinstance(owner, CommandOwner) and target.is_relative_to(authority)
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
    if sys.platform != "win32":
        return subprocess.run(
            *popenargs,
            input=input,
            capture_output=capture_output,
            timeout=timeout,
            check=check,
            **kwargs,
        )
    if timeout is None or isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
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
    options = suspended_options(kwargs)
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
                owner.group.terminate()
            if owner.proc is not None:
                owner.proc.wait(timeout=max(0, deadline - time.monotonic()))
            owner.group.drain(deadline)
            if owner.proc is not None:
                if communication_started and not communication_complete:
                    # Join CPython's pipe readers after stopping every writer.
                    owner.proc.communicate(timeout=max(0, deadline - time.monotonic()))
                for name in ("stdin", "stdout", "stderr"):
                    stream = getattr(owner.proc, name, None)
                    if stream is not None:
                        stream.close()
            owner.empty = True
            owner.group.close()
            PENDING.pop(token)
        except BaseException:
            owner.empty = False
            raise  # Keep handles/ownership; no caller may attest descendant exit.
