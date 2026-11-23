"""Run one test command inside a machine-wide test slot (user decision 197).

Usage: python -B test_slot.py -- <command> [args...]
At most N test commands run at once, N read from .tmp/pm-state/test-slots/max.
The workflow profile sets the ceiling and the count used if the file is absent.
The command waits for a free slot and returns the child exit code. A slot whose
owner process is gone is reclaimed.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import memory_hooks_config
import shared_file as shared

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_CONFIG = Path(__file__).resolve().with_name("memory_hooks.json")
SLOTS = ROOT / ".tmp" / "pm-state" / "test-slots"
POLL_SECONDS = 15.0
WINDOWS_INVALID_PARAMETER = 87
WINDOWS_STILL_ACTIVE = 259
WINDOWS_QUERY_LIMITED_INFORMATION = 0x1000
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
PID_MAX = (1 << (32 if NATIVE_WINDOWS else 31)) - 1  # Win32 DWORD or signed POSIX pid_t.
NANOSECONDS_PER_SECOND = 10**9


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
    announced = False
    while True:
        limit = _limit()
        shared.check_path(SLOTS)
        SLOTS.mkdir(parents=True, exist_ok=True)
        with shared.locked(_namespace(), timing=timing):
            for index in range(limit):
                slot = SLOTS / f"slot-{index}.lock"
                try:
                    return _claim(slot, data)
                except FileExistsError:
                    if _reclaim(slot, grace):
                        return _claim(slot, data)
        if not announced:
            print(f"test_slot: waiting for one of {limit} test slots", flush=True)
            announced = True
        time.sleep(POLL_SECONDS)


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
        code = subprocess.call(command)
    finally:
        try:
            _release(claim, timing)
        except OSError as exc:
            print(f"test_slot: {exc}", file=sys.stderr)
            release_failed = True
    return code or (2 if release_failed else 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
