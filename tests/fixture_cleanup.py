"""Test-only ownership and no-follow deletion for project-local fixture trees.

Under the accepted threat model (user decision 170b), concurrent same-user renames
inside the configured fixture root while tests run are out of scope (residuals R2-F1 and R2-F2).
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import shutil
import stat
import warnings
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

_FIXTURE_ROOT: ContextVar[Path | None] = ContextVar("configured_fixture_root", default=None)

# Win32 wire constants, independent of machine or deployment settings.
_GENERIC_READ = 0x80000000
_DELETE = 0x10000
_FILE_SHARE_READ = 1
_OPEN_EXISTING = 3
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_DISPOSITION_INFO = 4


def _redirected(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _directory_info(path: Path) -> os.stat_result:
    info = path.lstat()
    if _redirected(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Refusing redirected or non-directory fixture ancestor: {path}")
    return info


def _ancestors(path: Path) -> tuple[Path, ...]:
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Fixture paths must be absolute and contain no '..'")
    if any(part.casefold() == ".secrets" for part in path.parts):
        raise ValueError("Fixture paths cannot enter a secrets directory")
    return (*reversed(path.parents), path)


def resolve_configured_basetemp(given: str | os.PathLike[str], invocation_dir: Path) -> Path:
    """The absolute basetemp for a ``--basetemp`` value, resolved the way pytest does.

    pytest joins a relative value to the directory it was started in. A ``..`` component is
    refused before joining, relative or absolute (one fail-closed rule, no normalisation that
    could hide an escape); containment in the project root is still checked by
    ``fixture_root_scope``.
    """
    path, start = Path(given), Path(invocation_dir)
    if not start.is_absolute():
        raise ValueError("The invocation directory must be absolute")
    if ".." in path.parts:
        raise ValueError("Fixture paths must be absolute and contain no '..'")
    return path if path.is_absolute() else start / path


def _prepare_fixture_root(project_root: Path, fixture_root: Path) -> Path:
    root, base = Path(project_root), Path(fixture_root)
    _ancestors(base)
    if not base.is_relative_to(root):
        raise ValueError("Fixture root must remain inside the project root")
    for ancestor in _ancestors(root):
        _directory_info(ancestor)
    current = root
    for component in base.relative_to(root).parts:
        current /= component
        current.mkdir(exist_ok=True)
        _directory_info(current)
    return base


@contextlib.contextmanager
def fixture_root_scope(project_root: Path, *, fixture_root: Path) -> Iterator[None]:
    """Bind pytest's explicit basetemp; absent configuration never selects another directory."""
    base = _prepare_fixture_root(project_root, fixture_root)
    token = _FIXTURE_ROOT.set(base)
    try:
        yield
    finally:
        _FIXTURE_ROOT.reset(token)


def fixture_root_for(project_root: Path) -> Path:
    """Intersect a fixture's project subtree with the configured task scratch subtree."""
    base = _FIXTURE_ROOT.get()
    if base is None:
        raise ValueError("Fixture root has not been configured")
    root = Path(project_root)
    _ancestors(root)
    if base.is_relative_to(root):
        return base
    if root.is_relative_to(base):
        return root
    raise ValueError("Fixture project and configured root do not intersect")


@contextlib.contextmanager
def _windows_pin(
    path: Path, expected: os.stat_result, *, delete_access: bool = False
) -> Iterator[int]:
    """Deny rename/delete and reparse writes until traversal/permission repair ends."""
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    # No write/delete sharing; opening a reparse point never opens its target.
    access = _GENERIC_READ | (_DELETE if delete_access else 0)
    handle = create(
        str(path),
        access,
        _FILE_SHARE_READ,
        None,
        _OPEN_EXISTING,
        _FILE_FLAG_BACKUP_SEMANTICS | _FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        current = path.lstat()
        if _redirected(current) or not os.path.samestat(expected, current):
            raise ValueError(f"Refusing replaced fixture entry: {path}")
        yield handle
    finally:
        if not close(handle):
            raise ctypes.WinError(ctypes.get_last_error())


def _windows_delete_handle(handle: int) -> None:
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    delete = kernel.SetFileInformationByHandle
    delete.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    delete.restype = wintypes.BOOL
    disposition = ctypes.c_ubyte(1)  # FILE_DISPOSITION_INFO's BOOLEAN DeleteFile.
    if not delete(
        handle, _FILE_DISPOSITION_INFO, ctypes.byref(disposition), ctypes.sizeof(disposition)
    ):
        raise ctypes.WinError(ctypes.get_last_error())


def _windows_remove(path: Path, expected: os.stat_result) -> None:
    # Every traversed directory stays pinned until its children are removed.
    # rmtree's Windows walk cannot provide this replacement protection.
    with _windows_pin(path, expected, delete_access=True) as handle, os.scandir(path) as entries:
        if not expected.st_mode & stat.S_IWUSR:
            os.chmod(path, expected.st_mode | stat.S_IWUSR)
        for entry in entries:
            child = Path(entry.path)
            info = child.lstat()
            if _redirected(info):
                if stat.S_ISDIR(info.st_mode):
                    os.rmdir(child)
                else:
                    os.unlink(child)
            elif stat.S_ISDIR(info.st_mode):
                _windows_remove(child, info)
            else:
                try:
                    os.unlink(child)
                except PermissionError:
                    with _windows_pin(child, info):
                        current = child.lstat()
                        if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1:
                            raise ValueError(
                                f"Refusing chmod of shared fixture inode: {child}"
                            ) from None
                        os.chmod(child, current.st_mode | stat.S_IWUSR)
                    os.unlink(child)
        _windows_delete_handle(handle)


@contextlib.contextmanager
def _posix_open_directory(
    name: str | Path, expected: os.stat_result, *, parent_fd: int | None = None
) -> Iterator[int]:
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    try:
        if not os.path.samestat(expected, os.fstat(fd)):
            raise ValueError(f"Refusing replaced fixture directory: {name}")
        yield fd
    finally:
        os.close(fd)


def _posix_restore_directories(fd: int) -> None:
    info = os.fstat(fd)
    # Regular files need no chmod for POSIX unlink; directory links counts include
    # children and are not evidence of shared hard links. Preserve all mode bits.
    mode = stat.S_IMODE(info.st_mode) | stat.S_IRWXU
    if mode != stat.S_IMODE(info.st_mode):
        os.fchmod(fd, mode)
    with os.scandir(fd) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                with _posix_open_directory(entry.name, info, parent_fd=fd) as child_fd:
                    _posix_restore_directories(child_fd)


@dataclass(frozen=True)
class OwnedFixtureDirectory:
    """An exclusive allocation, including identities of its authorized ancestors."""

    directory: Path
    project_root: Path
    fixture_root: Path
    identity: os.stat_result
    ancestors: tuple[tuple[Path, os.stat_result], ...]

    @classmethod
    def create(cls, project_root: Path, name: str, *, fixture_root: Path) -> OwnedFixtureDirectory:
        if not name or Path(name).name != name or name in {".", ".."}:
            raise ValueError("Fixture name must be one directory component")
        root = Path(project_root)
        base = _prepare_fixture_root(root, fixture_root)
        ancestors = tuple((path, _directory_info(path)) for path in _ancestors(base))
        directory = base / name
        directory.mkdir()  # Exclusive creation, never adopt another task's tree.
        return cls(directory, root, base, _directory_info(directory), ancestors)

    def cleanup(self) -> None:
        """Refuse lost ownership; report deletion failures without hiding test failures."""
        try:
            base = self.fixture_root
            if (
                self.directory.parent != base
                or not base.is_relative_to(self.project_root)
                or self.ancestors[-1][0] != base
            ):
                raise ValueError("Refusing directory outside the recorded fixture root")
            for path, expected in self.ancestors:
                if not os.path.samestat(expected, _directory_info(path)):
                    raise ValueError(f"Refusing replaced fixture ancestor: {path}")
            try:
                current = _directory_info(self.directory)
            except FileNotFoundError:
                return  # Repeated close/teardown is harmless.
            if not os.path.samestat(self.identity, current):
                raise ValueError(f"Refusing replaced fixture directory: {self.directory}")
            with contextlib.ExitStack() as stack:
                if os.name == "nt":
                    for path, expected in self.ancestors:
                        stack.enter_context(_windows_pin(path, expected))
                    _windows_remove(self.directory, self.identity)
                else:
                    if not shutil.rmtree.avoids_symlink_attacks:
                        raise ValueError("This platform lacks fd-safe fixture deletion")
                    parent_fd = None
                    for path, expected in self.ancestors:
                        name = path if parent_fd is None else path.name
                        parent_fd = stack.enter_context(
                            _posix_open_directory(name, expected, parent_fd=parent_fd)
                        )
                    self._remove_posix(parent_fd)
        except Exception as exc:
            warnings.warn(f"Fixture cleanup refused or failed: {exc}", stacklevel=2)

    def _remove_posix(self, base_fd: int) -> None:
        def onexc(function: object, path: str, exc: OSError) -> None:
            # rmtree('.') deletes contents through the owned fd, then attempts
            # rmdir('.'), which POSIX forbids. Remove the name separately below.
            if (
                function is os.rmdir
                and path == "."
                and exc.errno
                in {
                    errno.EINVAL,
                    errno.EBUSY,
                }
            ):
                return
            raise exc

        with _posix_open_directory(
            self.directory.name, self.identity, parent_fd=base_fd
        ) as directory_fd:
            _posix_restore_directories(directory_fd)
            shutil.rmtree(".", dir_fd=directory_fd, onexc=onexc)
        current = os.lstat(self.directory.name, dir_fd=base_fd)
        if _redirected(current) or not os.path.samestat(self.identity, current):
            raise ValueError("Refusing replaced fixture directory after content deletion")
        os.rmdir(self.directory.name, dir_fd=base_fd)


def _safe_cleanup_fixture_dir(
    directory: Path,
    *,
    project_root: Path | None = None,
    ownership: OwnedFixtureDirectory | None = None,
) -> None:
    """Compatibility refusal entry point: a pathname alone never grants ownership."""
    if (
        ownership is None
        or project_root != ownership.project_root
        or directory != ownership.directory
    ):
        warnings.warn("Refusing fixture deletion without recorded ownership", stacklevel=2)
        return
    ownership.cleanup()
