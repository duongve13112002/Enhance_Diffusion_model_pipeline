"""Explicit Windows Job Object and Linux parent-death process ownership."""

from __future__ import annotations

import ctypes
import os
import signal
import sys
from pathlib import Path
from typing import Any


class ProcessOwnershipError(RuntimeError):
    """The operating system could not establish required child ownership."""


MAX_OWNED_PROCESSES = 4096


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

    def __init__(self) -> None:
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
        if self._handle:
            if not self._kernel.CloseHandle(self._handle):
                raise ProcessOwnershipError("Windows owned job handle did not close")
            self._handle = None
