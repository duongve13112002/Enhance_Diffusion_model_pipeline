"""Cross-process exclusion for host-owned filesystem state on Windows and Linux."""

from __future__ import annotations

import errno
import importlib.util
import os
import stat
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple, Protocol

BINARY = getattr(os, "O_BINARY", 0)
MUTEX_SUFFIX = ".mutex"
LOCK_BYTES = 1  # Windows byte-range lock starts at offset zero, including on an empty file.


class SettingsReader(Protocol):
    def int_(self, field: str) -> int: ...


class LockTiming(NamedTuple):
    timeout_seconds: int
    retry_milliseconds: int


class LockTimeoutError(TimeoutError):
    """The shared-file operation could not acquire its mutex within budget."""


def lock_timing(settings: SettingsReader | None = None) -> LockTiming:
    if settings is None:
        source = Path(__file__).resolve().with_name("memory_hooks_config.py")
        spec = importlib.util.spec_from_file_location("shared_file_config", source)
        if spec is None or spec.loader is None:
            raise OSError(f"cannot load {source}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        settings = module.load()
    assert settings is not None
    try:
        return LockTiming(
            settings.int_("shared_file_lock_timeout_seconds"),
            settings.int_("shared_file_lock_retry_milliseconds"),
        )
    except Exception as exc:
        # Each entry point retains its existing filesystem failure contract.
        raise OSError(str(exc)) from exc


def check_path(path: Path) -> None:
    """Refuse linked or redirected paths in the existing host-owned namespace."""
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError(f"linked shared-file path refused: {part}")


def verify_fd(path: Path, fd: int) -> os.stat_result:
    check_path(path)
    info, named = os.fstat(fd), path.lstat()
    if not (
        stat.S_ISREG(info.st_mode)
        and stat.S_ISREG(named.st_mode)
        and info.st_nlink == named.st_nlink == 1
        and os.path.samestat(info, named)
    ):
        raise OSError(f"shared-file identity refused: {path}")
    return info


def open_file(path: Path, flags: int) -> int:
    check_path(path)
    # A wrong file type must not block an open before descriptor validation.
    flags |= BINARY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if flags & os.O_CREAT and not flags & os.O_EXCL:
        # Opening an existing name must never follow a dangling link to create a target.
        try:
            fd = os.open(path, flags | os.O_EXCL)
        except FileExistsError:
            fd = os.open(path, flags & ~os.O_CREAT)
    else:
        fd = os.open(path, flags)
    try:
        verify_fd(path, fd)
    except BaseException:
        os.close(fd)
        raise
    return fd


def try_lock(fd: int) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, LOCK_BYTES)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return False
        raise
    return True


@contextmanager
def locked(
    path: Path, *, timing: LockTiming | None = None, deadline: float | None = None
) -> Iterator[None]:
    """Lock a stable sibling of path. Keep the sidecar for the namespace's lifetime."""
    if timing is None:
        timing = lock_timing()
    until = time.monotonic() + timing.timeout_seconds
    if deadline is not None:
        until = min(until, deadline)
    mutex = path.with_name(path.name + MUTEX_SUFFIX)
    fd = open_file(mutex, os.O_CREAT | os.O_RDWR)
    try:
        remaining = until - time.monotonic()
        while remaining > 0:
            if try_lock(fd):
                verify_fd(mutex, fd)
                if time.monotonic() < until:
                    yield
                    return
                break
            remaining = until - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, timing.retry_milliseconds / 1000))
            remaining = until - time.monotonic()
        raise LockTimeoutError(f"timed out locking {path}")
    finally:
        # Closing the only descriptor releases the kernel lock, including on exceptions.
        os.close(fd)


def write_once(fd: int, data: bytes) -> None:
    if os.write(fd, data) != len(data):
        raise OSError("short shared-file write")


def append_bytes(path: Path, data: bytes, *, deadline: float | None = None) -> None:
    with locked(path, deadline=deadline):
        fd = open_file(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND)
        try:
            write_once(fd, data)
        finally:
            os.close(fd)


def replace_bytes_locked(path: Path, data: bytes) -> None:
    """Publish a whole mailbox while its caller holds the destination mutex."""
    check_path(path)
    temp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    fd = open_file(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        try:
            write_once(fd, data)
        finally:
            os.close(fd)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
