"""Project-root-aware filesystem path validation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath


class ProjectPathError(ValueError):
    """Raised when a configured path is outside its permitted project area."""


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
