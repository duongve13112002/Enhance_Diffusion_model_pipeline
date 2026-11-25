"""Run one test command inside a machine-wide test slot (user decisions 197, 715).

Usage: python -B test_slot.py -- <command> [args...]
At most N test commands run at once, N read from .tmp/pm-state/test-slots/max
(4 normally, 2 while a GPU job runs; the ceiling). Decision 715: slot 0 is always admissible; any further slot is
admissible only while BOTH free physical memory and free commit memory are at
least `extra_slot_min_free_gib` (tools/agent-workflow/test_slot.json), measured
on every poll. A missing or invalid config, or a memory read failure, admits
slot 0 only. The command waits for a slot, runs, and its exit code is returned.
A slot whose owner process is gone is reclaimed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / ".tmp" / "pm-state" / "test-slots"
CONFIG = Path(__file__).with_name("test_slot.json")
POLL_SECONDS = 15.0
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
GIB = 1024**3
_ANNOUNCED_REASONS: set[str] = set()


def _limit() -> int:
    try:
        value = int((SLOTS / "max").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 2  # Unknown state: assume the stricter GPU-time limit.
    return value if 1 <= value <= 8 else 2


def _note_once(reason: str) -> None:
    if reason not in _ANNOUNCED_REASONS:
        _ANNOUNCED_REASONS.add(reason)
        print(f"test_slot: {reason}", flush=True)


def _threshold_gib() -> float | None:
    """Return the configured extra-slot threshold, or None (slot 0 only)."""
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        value = data["extra_slot_min_free_gib"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        _note_once(f"extra slots disabled, config {CONFIG.name} unusable ({type(exc).__name__})")
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not 0 < value < float("inf")
    ):
        _note_once(
            f"extra slots disabled, extra_slot_min_free_gib={value!r} is not a positive number"
        )
        return None
    return float(value)


def _read_memory() -> tuple[int, int]:
    """Return (free physical bytes, free commit bytes) for this machine."""
    if NATIVE_WINDOWS:
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx failed")
        return int(status.ullAvailPhys), int(status.ullAvailPageFile)
    fields: dict[str, int] = {}
    for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
        name, _, rest = line.partition(":")
        fields[name] = int(rest.split()[0]) * 1024  # values are in kB
    return fields["MemAvailable"], fields["CommitLimit"] - fields["Committed_AS"]


def _extra_slot_block() -> str | None:
    """Return why slots >= 1 are refused right now, or None when admissible."""
    threshold = _threshold_gib()
    if threshold is None:
        return "extra slots disabled by config"
    try:
        phys, commit = _read_memory()
    except (OSError, ValueError, KeyError, IndexError) as exc:
        return f"memory read failed ({type(exc).__name__}), slot 0 only"
    if phys >= threshold * GIB and commit >= threshold * GIB:
        return None
    return (
        f"free RAM {phys / GIB:.1f} GiB / free commit {commit / GIB:.1f} GiB, "
        f"need both >= {threshold:g} GiB for an extra slot"
    )


def _alive(pid: int) -> bool:
    if NATIVE_WINDOWS:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _try_slot(index: int) -> Path | None:
    slot = SLOTS / f"slot-{index}.lock"
    try:
        fd = os.open(slot, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            owner = int(slot.read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            return None
        if not _alive(owner):
            slot.unlink(missing_ok=True)
        return None
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(f"{os.getpid()} {time.strftime('%Y-%m-%dT%H:%M:%S')} {os.getcwd()}\n")
    return slot


def _acquire() -> Path:
    SLOTS.mkdir(parents=True, exist_ok=True)
    announced = ""
    while True:
        ceiling = _limit()
        block = _extra_slot_block() if ceiling > 1 else "ceiling is 1"
        for index in range(ceiling if block is None else 1):
            slot = _try_slot(index)
            if slot is not None:
                return slot
        message = f"waiting for a test slot (ceiling {ceiling}): " + (
            "slot busy" if block is None else f"slot 0 busy; {block}"
        )
        if message != announced:
            print(f"test_slot: {message}", flush=True)
            announced = message
        time.sleep(POLL_SECONDS)


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") == len(argv) - 1:
        print("usage: test_slot.py -- <command> [args...]", file=sys.stderr)
        return 2
    command = argv[argv.index("--") + 1 :]
    slot = _acquire()
    try:
        return subprocess.call(command)
    finally:
        slot.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
