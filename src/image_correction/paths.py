"""Project-root-aware filesystem path validation."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from os.path import normcase
from pathlib import Path, PureWindowsPath


class ProjectPathError(ValueError):
    """Raised when a configured path is outside its permitted project area."""


def _contained_runtime_path(project_root: Path, scope: Path, target: Path) -> Path:
    resolved = resolve_project_path(project_root, target)
    if not resolved.is_relative_to(scope):
        raise ProjectPathError("Managed runtime path escaped its configured root.")
    return resolved


def is_managed_service_id(service_id: str) -> bool:
    """Check the portable on-disk service identifier."""
    return (
        re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", service_id) is not None
        and not service_id.endswith(".")
        and not PureWindowsPath(service_id).is_reserved()
    )


def managed_environment_paths(
    project_root: Path, cache_root: Path, temp_root: Path, service_id: str | None
) -> dict[str, str]:
    """Resolve every exported directory before creating either service root."""
    if service_id is not None and not is_managed_service_id(service_id):
        raise ProjectPathError("Managed service ID is not a safe path component.")
    cache = resolve_project_path(project_root, cache_root, approved_directories={".cache"})
    temp = resolve_project_path(project_root, temp_root, approved_directories={".tmp"})
    cache_scope = cache if service_id is None else cache / service_id
    temp_scope = temp if service_id is None else temp / service_id
    if (
        _contained_runtime_path(project_root, cache, cache_scope) != cache_scope
        or _contained_runtime_path(project_root, temp, temp_scope) != temp_scope
    ):
        raise ProjectPathError("Managed service scope resolves to another directory.")
    cache_entries = {
        "HF_HOME": cache_scope / "huggingface",
        "HF_HUB_CACHE": cache_scope / "huggingface" / "hub",
        "HUGGINGFACE_HUB_CACHE": cache_scope / "huggingface" / "hub",
        "HF_XET_CACHE": cache_scope / "huggingface" / "xet",
        "TORCH_HOME": cache_scope / "torch",
        "XDG_CACHE_HOME": cache_scope / "xdg",
        "CUDA_CACHE_PATH": cache_scope / "cuda",
        "PYTHONPYCACHEPREFIX": cache_scope / "pycache",
        "IMAGE_CORRECTION_MANAGED_CACHE_ROOT": cache_scope,
    }
    values = {
        name: str(_contained_runtime_path(project_root, cache_scope, value))
        for name, value in cache_entries.items()
    }
    cache_scope.mkdir(parents=True, exist_ok=True)
    temp_scope.mkdir(parents=True, exist_ok=True)
    if (
        _contained_runtime_path(project_root, cache, cache_scope) != cache_scope
        or _contained_runtime_path(project_root, temp, temp_scope) != temp_scope
        or any(
            str(_contained_runtime_path(project_root, cache_scope, path)) != values[name]
            for name, path in cache_entries.items()
        )
    ):
        raise ProjectPathError("Managed runtime path changed during setup.")
    values.update(
        dict.fromkeys(
            ("TEMP", "TMP", "TMPDIR", "IMAGE_CORRECTION_MANAGED_TEMP_ROOT"), str(temp_scope)
        )
    )
    return values


@contextmanager
def scoped_runtime_environment(values: Mapping[str, str]) -> Iterator[None]:
    """Apply validated service paths for one listener process and restore its caller's state."""
    previous = {name: os.environ.get(name) for name in values}
    previous_temp = tempfile.tempdir
    try:
        os.environ.update(values)
        # tempfile can have cached the parent directory before the listener started.
        tempfile.tempdir = values["TEMP"]
        yield
    finally:
        tempfile.tempdir = previous_temp
        for name, original in previous.items():
            if original is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = original


def managed_worker_environment_paths(
    project_root: Path, cache_root: str, temp_root: str, cache_leaves: Mapping[str, str]
) -> dict[str, str]:
    """Prepare worker caches after verifying every leaf against its own service root."""

    cache = resolve_project_path(project_root, cache_root, approved_directories={".cache"})
    temp = resolve_project_path(project_root, temp_root, approved_directories={".tmp"})
    leaves = {
        name: _contained_runtime_path(project_root, cache, cache / relative)
        for name, relative in cache_leaves.items()
    }
    for directory in (*dict.fromkeys(leaves.values()), temp):
        directory.mkdir(parents=True, exist_ok=True)
    if _contained_runtime_path(project_root, temp, temp) != temp or any(
        _contained_runtime_path(project_root, cache, cache / cache_leaves[name]) != path
        for name, path in leaves.items()
    ):
        raise ProjectPathError("Managed runtime path changed during setup.")
    values = {name: str(path) for name, path in leaves.items()}
    values.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(temp)))
    return values


APPROVED_PROJECT_DIRECTORIES = frozenset(
    {".cache", ".secrets", ".tmp", ".venv", "build", "models", "runs", "wheelhouse"}
)


# Protocol-bound: the one tracked directory (beside the approved ones) that may hold the committed
# copy of an LMF-1 authority report; ``ProjectPaths.resolve_authority_report`` is its only reader.
AUTHORITY_REPORT_DIRECTORY = ("configs", "authority")


def _contains_parent_reference(path: str | Path) -> bool:
    """Return whether a supplied path uses traversal, before normalization."""

    text = str(path).replace("\\", "/")
    return ".." in text.split("/")


def _without_extended_drive_prefix(path: str | Path) -> str:
    """Compare equivalent Windows drive paths without altering device or UNC paths."""

    text = str(path)
    if (
        text.startswith("\\\\?\\")
        and len(text) >= 7
        and text[4].isascii()
        and text[4].isalpha()
        and text[5] == ":"
        and text[6] in {"\\", "/"}
    ):
        return text[4:]
    return text


def resolved_path_key(path: Path) -> str:
    """Key a resolved path by its native case and drive spelling."""
    return normcase(_without_extended_drive_prefix(path))


def _has_foreign_windows_drive(candidate: str | Path, root: Path) -> bool:
    """Reject a Windows drive-qualified path that cannot be inside ``root``."""

    windows_candidate = PureWindowsPath(_without_extended_drive_prefix(candidate))
    if not windows_candidate.drive:
        return False
    root_drive = PureWindowsPath(_without_extended_drive_prefix(root)).drive
    return not root_drive or windows_candidate.drive.casefold() != root_drive.casefold()


def resolve_project_root(root: str | Path) -> Path:
    """Resolve an existing project directory without trusting the current directory."""

    resolved = Path(root).expanduser().resolve(strict=True)
    if not resolved.is_dir():
        raise ProjectPathError("Project root must be an existing directory.")
    return resolved


def resolve_project_path(
    root: str | Path,
    candidate: str | Path,
    *,
    approved_directories: Iterable[str] | None = None,
    allow_root: bool = False,
    require_exists: bool = False,
) -> Path:
    """Resolve a path and prove that its real target stays below ``root``.

    Traversal is rejected before resolving, while resolving existing components
    catches symlink and Windows junction escapes.  When approved directories are
    supplied, the first component below the root must be one of them.
    """

    resolved_root = resolve_project_root(root)
    if _contains_parent_reference(candidate):
        raise ProjectPathError("Path traversal is not permitted.")
    if _has_foreign_windows_drive(candidate, resolved_root):
        raise ProjectPathError("A path on another drive is not permitted.")

    supplied = Path(candidate).expanduser()
    combined = supplied if supplied.is_absolute() else resolved_root / supplied
    try:
        resolved = combined.resolve(strict=False)
    except OSError as error:
        raise ProjectPathError("Path could not be resolved safely.") from error

    try:
        relative = Path(_without_extended_drive_prefix(resolved)).relative_to(
            Path(_without_extended_drive_prefix(resolved_root))
        )
    except ValueError as error:
        raise ProjectPathError("Path must remain inside the project root.") from error

    if not relative.parts and not allow_root:
        raise ProjectPathError("The project root itself is not an artifact path.")
    if approved_directories is not None and relative.parts:
        approved = frozenset(approved_directories)
        if relative.parts[0] not in approved:
            raise ProjectPathError("Path is not in an approved project directory.")
    if require_exists and not resolved.exists():
        raise ProjectPathError("Required project path does not exist.")
    return resolved


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    """Validated project directories used for managed artifacts and runtime data."""

    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", resolve_project_root(self.root))

    def resolve(
        self,
        candidate: str | Path,
        *,
        approved_directories: Iterable[str] | None = APPROVED_PROJECT_DIRECTORIES,
        allow_root: bool = False,
        require_exists: bool = False,
    ) -> Path:
        """Validate a configured artifact path against this project root."""

        return resolve_project_path(
            self.root,
            candidate,
            approved_directories=approved_directories,
            allow_root=allow_root,
            require_exists=require_exists,
        )

    def resolve_authority_report(
        self, candidate: str | Path, *, require_exists: bool = False
    ) -> Path:
        """Resolve an LMF-1 authority report path (``language_fields.authority``).

        Allowed: every approved top-level directory (as ``resolve``) and, in addition, the one
        tracked directory ``configs/authority`` (the committed byte-identical copy of an accepted
        report). The rest of ``configs/`` stays refused. The check runs on the RESOLVED target, so
        a link or junction below an allowed directory that points into ``configs/`` outside
        ``configs/authority`` is refused too; traversal, foreign drives and an escape from the
        root are refused by the same containment checks as ``resolve``.
        """

        resolved = self.resolve(candidate, approved_directories=None, require_exists=require_exists)
        relative = Path(_without_extended_drive_prefix(resolved)).relative_to(
            Path(_without_extended_drive_prefix(self.root))
        )
        parts = relative.parts
        if parts[0] in APPROVED_PROJECT_DIRECTORIES or (
            parts[:2] == AUTHORITY_REPORT_DIRECTORY and len(parts) > 2
        ):
            return resolved
        raise ProjectPathError(
            "Authority report is not in an approved project directory or configs/authority."
        )

    def directory(self, name: str, *, create: bool = False) -> Path:
        """Return one approved top-level directory, optionally creating it."""

        if name not in APPROVED_PROJECT_DIRECTORIES:
            raise ProjectPathError("Directory name is not approved for project artifacts.")
        path = self.resolve(name)
        if create:
            path.mkdir(parents=True, exist_ok=True)
            path = self.resolve(path, require_exists=True)
        return path

    def ensure_runtime_directories(self) -> tuple[Path, ...]:
        """Create the non-secret directories needed by managed project services."""

        return tuple(
            self.directory(name, create=True)
            for name in sorted(APPROVED_PROJECT_DIRECTORIES - {".secrets", ".venv"})
        )
