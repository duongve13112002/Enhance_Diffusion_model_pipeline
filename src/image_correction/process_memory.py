"""Resident-memory facts of the current process, for warm-pool budget proofs.

A warm worker keeps its model loaded after its queue drains, so its parent compares the
worker's own report with the profile's budgets before it arms an idle deadline. Every
query here is fail-closed: an unsupported platform, an unreadable counter or an invalid
value raises ``ProcessMemoryError`` and the caller reports no memory at all.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any


class ProcessMemoryError(RuntimeError):
    """A memory counter could not be read; callers must treat the worker as unproven."""


def _linux_resident_bytes(read_statm: Callable[[], str], page_size: int) -> int:
    fields = read_statm().split()
    if len(fields) < 2 or not fields[1].isdecimal():
        raise ProcessMemoryError("/proc/self/statm is malformed")
    return int(fields[1]) * page_size


def _windows_resident_bytes() -> int:
    if sys.platform != "win32":
        raise ProcessMemoryError("the Windows counter is read on Windows only")
    import ctypes
    from ctypes import wintypes

    class _Counters(ctypes.Structure):
        _fields_ = (
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        )

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(_Counters),
        wintypes.DWORD,
    )
    kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = _Counters()
    counters.cb = ctypes.sizeof(_Counters)
    if not kernel32.K32GetProcessMemoryInfo(
        kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
    ):
        raise ProcessMemoryError("GetProcessMemoryInfo failed")
    return int(counters.WorkingSetSize)


def _page_size() -> int:
    if sys.platform == "win32":
        raise ProcessMemoryError("page size is queried on Linux only")
    return os.sysconf("SC_PAGE_SIZE")


def process_resident_bytes(
    *,
    platform: str | None = None,
    read_statm: Callable[[], str] | None = None,
    page_size: int | None = None,
) -> int:
    """Return the resident set size of this process; raise on any unproven value."""

    selected = sys.platform if platform is None else platform
    try:
        if selected == "linux":
            reader = read_statm or (lambda: Path("/proc/self/statm").read_text(encoding="ascii"))
            size = page_size if page_size is not None else _page_size()
            value = _linux_resident_bytes(reader, size)
        elif selected == "win32":
            value = _windows_resident_bytes()
        else:
            raise ProcessMemoryError("process memory is not queryable on this platform")
    except ProcessMemoryError:
        raise
    except (OSError, ValueError, AttributeError) as error:
        raise ProcessMemoryError("process memory query failed") from error
    if type(value) is not int or value <= 0:
        raise ProcessMemoryError("process memory query returned an invalid value")
    return value


def cuda_memory_facts(torch: Any, device: str) -> tuple[int, int, int] | None:
    """Return ``(reserved, free, total)`` bytes of one CUDA device, ``None`` for the CPU.

    ``reserved`` is this process's allocator reservation (``torch.cuda.memory_reserved``);
    it excludes the CUDA context, so the profile's VRAM budget is a budget on the
    allocator. ``free`` and ``total`` come from ``torch.cuda.mem_get_info`` and include
    other processes, so they are evidence only.
    """

    if device == "cpu":
        return None
    if not device.startswith("cuda:") or not device[5:].isdecimal():
        raise ProcessMemoryError("worker device is not a CUDA index")
    index = int(device[5:])
    try:
        reserved = int(torch.cuda.memory_reserved(index))
        free, total = torch.cuda.mem_get_info(index)
    except Exception as error:
        raise ProcessMemoryError("CUDA memory query failed") from error
    values = (reserved, int(free), int(total))
    if any(value < 0 for value in values) or values[1] > values[2]:
        raise ProcessMemoryError("CUDA memory query returned an invalid value")
    return values
