"""Host-owned containment and a bounded zero-members barrier before ACL reset.

Win32 ABI/wire declarations follow Job Objects (PM finish brief): an unnamed,
non-inheritable kill-on-close job contains a gated trusted wrapper before it can
spawn the worker. POSIX uses the new session created by Popen. Kernel behavior
requires PM host qualification; unit tests inject both platform layers.
"""

from __future__ import annotations

import ctypes
import json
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
        }
        for name, (args, result) in declarations.items():
            function = getattr(kernel, name)
            function.argtypes, function.restype = args, result
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise TreeError("CreateJobObjectW failed")
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(
            self.handle, JOB_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise TreeError("SetInformationJobObject failed")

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

    def terminate(self) -> None:
        if not self.kernel.TerminateJobObject(self.handle, FORCED_EXIT):
            raise TreeError("TerminateJobObject failed")

    def close(self) -> None:
        if self.handle:
            if not self.kernel.CloseHandle(self.handle):
                raise TreeError("CloseHandle failed")
            self.handle = None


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
        if self.platform == "win32":
            self.group = self.job_factory()
        else:
            raise TreeError("unsupported: a qualified kernel-backed descendant owner is required")
        # -S prevents site/.pth startup code from running before assignment.
        command = [str(self.python), "-B", "-I", "-S", str(self.wrapper), "--", *command]
        options = {
            **options,
            "stdin": subprocess.PIPE,
            "start_new_session": False,
        }
        self.worker["_owned_process_exit"] = False
        self.proc = popen(command, **options)
        self.record("gated")
        self.created = on_spawn(self.proc, self.receipt)
        self.group.assign(self.proc)
        self.assigned = True
        self.record("assigned")
        if self.proc.stdin.write(GO) != len(GO):
            raise TreeError("wrapper gate byte was not written completely")
        self.proc.stdin.flush()
        self.released = True
        self.proc.stdin.close()
        self.record("running")

    def finish(self, timeout_seconds: int, poll_milliseconds: int, natural_exit: bool) -> bool:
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
                # The trusted wrapper's gate never opened: this Popen is childless.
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
