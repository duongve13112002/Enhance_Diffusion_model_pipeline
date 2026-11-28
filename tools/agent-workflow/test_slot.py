"""Run one test command inside a machine-wide test slot (user decisions 197, 715).

Usage: python -B test_slot.py -- <command> [args...]
At most N test commands run at once, N read from .tmp/pm-state/test-slots/max.
The workflow profile sets the ceiling and the count used if the file is absent.
Decision 715: slot 0 is always admissible; any further slot is admissible only
while BOTH free physical memory and free commit memory are at least
`extra_slot_min_free_gib` (tools/agent-workflow/test_slot.json), measured on
every poll. A missing or invalid config, or a memory read failure, admits slot 0
only. The command waits for a free slot and returns the child exit code. A slot
whose owner process is gone is reclaimed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import memory_hooks_config
import shared_file as shared
import spawn_flags

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_CONFIG = Path(__file__).resolve().with_name("memory_hooks.json")
SLOTS = ROOT / ".tmp" / "pm-state" / "test-slots"
CONFIG = Path(__file__).with_name("test_slot.json")
POLL_SECONDS = 15.0
WINDOWS_INVALID_PARAMETER = 87
WINDOWS_STILL_ACTIVE = 259
WINDOWS_QUERY_LIMITED_INFORMATION = 0x1000
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
PID_MAX = (1 << (32 if NATIVE_WINDOWS else 31)) - 1  # Win32 DWORD or signed POSIX pid_t.
NANOSECONDS_PER_SECOND = 10**9
GIB = 1024**3
_ANNOUNCED_REASONS: set[str] = set()


class SlotConfigurationError(ValueError):
    """The effective slot count could not be admitted."""


def _settings() -> shared.SettingsReader:
    return memory_hooks_config.load(WORKFLOW_CONFIG)


def _required(settings: shared.SettingsReader, field: str) -> int:
    try:
        return settings.int_(field)
    except Exception as exc:
        raise SlotConfigurationError(str(exc)) from None


def _limit(settings: shared.SettingsReader | None = None) -> int:
    if settings is None:
        settings = _settings()
    maximum = _required(settings, "test_slot_max_count")
    missing_count = _required(settings, "test_slot_missing_max_count")
    path = SLOTS / "max"
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
        if not text.isascii() or not text.isdecimal():
            raise ValueError("expected decimal digits")
        value = int(text)
    except FileNotFoundError:
        if path.is_symlink():
            raise SlotConfigurationError(f"{path}: broken link") from None
        return missing_count
    except (OSError, ValueError) as exc:
        raise SlotConfigurationError(f"{path}: expected a readable integer ({exc})") from None
    if value <= 0 or value > maximum:
        raise SlotConfigurationError(f"{path}: count {value} outside 1..{maximum}")
    return value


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


def _alive(pid: int) -> bool | None:
    # Reject invalid PIDs before either a native query or a POSIX signal.
    if type(pid) is not int or not 0 < pid <= PID_MAX:
        return False
    if NATIVE_WINDOWS:
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(WINDOWS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False if ctypes.get_last_error() == WINDOWS_INVALID_PARAMETER else None
        code = wintypes.DWORD()
        try:
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            return code.value == WINDOWS_STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return None
    return True


class Claim(NamedTuple):
    path: Path
    identity: tuple[int, int, bytes]


def _inspect(path: Path) -> tuple[Claim, int, int | None]:
    with os.fdopen(shared.open_file(path, os.O_RDONLY), "rb") as handle:
        info = os.fstat(handle.fileno())
        data = handle.read()
    first = data.split(None, 1)
    owner = None
    if first and first[0].isdigit():
        try:
            pid = int(first[0])
        except ValueError:
            pass
        else:
            if 0 < pid <= PID_MAX:
                owner = pid
    return Claim(path, (info.st_dev, info.st_ino, data)), info.st_mtime_ns, owner


def _stale(owner: int | None, modified_ns: int, grace: int) -> bool:
    if owner is not None:
        return _alive(owner) is False
    return time.time_ns() - modified_ns >= grace * NANOSECONDS_PER_SECOND


def _reclaim(slot: Path, grace: int) -> bool:
    claim, modified, owner = _inspect(slot)
    if not _stale(owner, modified, grace):
        return False
    aside = slot.with_name(f"{slot.name}.stale-{uuid.uuid4().hex}")
    slot.rename(aside)
    removed = False
    try:
        moved, modified, owner = _inspect(aside)
        if moved.identity != claim.identity or not _stale(owner, modified, grace):
            return False
        aside.unlink()
        removed = True
        return True
    finally:
        if not removed:
            # The namespace mutex protects the absence check and atomic restore.
            try:
                try:
                    slot.lstat()
                except FileNotFoundError:
                    aside.rename(slot)
                else:
                    raise FileExistsError(str(slot))
            except OSError as exc:
                raise OSError(f"cannot restore test slot {slot} from {aside}: {exc}") from exc


def _claim(slot: Path, data: bytes) -> Claim:
    fd = shared.open_file(slot, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        try:
            info = os.fstat(fd)
            shared.write_once(fd, data)
        finally:
            os.close(fd)
    except BaseException:
        slot.unlink()
        raise
    return Claim(slot, (info.st_dev, info.st_ino, data))


def _namespace() -> Path:
    return SLOTS / "slots"


def _release(claim: Claim, timing: shared.LockTiming) -> None:
    with shared.locked(_namespace(), timing=timing):
        try:
            current, _, _ = _inspect(claim.path)
        except FileNotFoundError:
            return
        if current == claim:
            claim.path.unlink()


def _acquire(timing: shared.LockTiming, grace: int) -> Claim:
    data = (
        f"{os.getpid()} {time.strftime('%Y-%m-%dT%H:%M:%S')} {os.getcwd()}\n{uuid.uuid4().hex}\n"
    ).encode()
    announced = ""
    while True:
        limit = _limit()
        block = _extra_slot_block() if limit > 1 else "ceiling is 1"
        shared.check_path(SLOTS)
        SLOTS.mkdir(parents=True, exist_ok=True)
        with shared.locked(_namespace(), timing=timing):
            for index in range(limit if block is None else 1):
                slot = SLOTS / f"slot-{index}.lock"
                try:
                    return _claim(slot, data)
                except FileExistsError:
                    if _reclaim(slot, grace):
                        return _claim(slot, data)
        message = f"waiting for a test slot (ceiling {limit}): " + (
            "slot busy" if block is None else f"slot 0 busy; {block}"
        )
        if message != announced:
            print(f"test_slot: {message}", flush=True)
            announced = message
        time.sleep(POLL_SECONDS)


def _child_options() -> dict[str, Any]:
    """Options of the limited command (decision 756): no console window on Windows. A child created that way and
    given no redirection receives no standard handles of its parent (CPython sets STARTF_USESTDHANDLES only when one
    is passed), so its output would vanish when this process runs with pipes; the host's own handles are therefore
    passed explicitly. Off Windows nothing changes: the child inherits them."""
    options: dict[str, Any] = spawn_flags.with_no_window()
    if "creationflags" in options:
        # A missing stream (no console, closed handle) has nothing to inherit: DEVNULL, never a hidden console.
        for name, stream in (
            ("stdin", sys.__stdin__),
            ("stdout", sys.__stdout__),
            ("stderr", sys.__stderr__),
        ):
            options[name] = subprocess.DEVNULL if stream is None else stream
    return options


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") == len(argv) - 1:
        print("usage: test_slot.py -- <command> [args...]", file=sys.stderr)
        return 2
    command = argv[argv.index("--") + 1 :]
    try:
        settings = _settings()
        grace = _required(settings, "test_slot_ownerless_lock_grace_seconds")
        timing = shared.lock_timing(settings)
        claim = _acquire(timing, grace)
    except (SlotConfigurationError, OSError) as exc:
        print(f"test_slot: {exc}", file=sys.stderr)
        return 2
    release_failed = False
    try:
        code = subprocess.call(command, **_child_options())
    finally:
        try:
            _release(claim, timing)
        except OSError as exc:
            print(f"test_slot: {exc}", file=sys.stderr)
            release_failed = True
    return code or (2 if release_failed else 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
