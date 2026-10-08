"""Explicit hash bindings for disposable copies of branch-owned runtime inputs."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .paths import ProjectPathError, ProjectPaths


class TrackedInputError(ValueError):
    """A payload-free setup failure with a validated relative path."""

    def __init__(self, path: str, failure: str) -> None:
        TrackedInputBinding.validate_path(path)
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,127}", failure):
            raise ValueError("setup diagnostic class is invalid")
        self.path = path
        self.failure = failure
        super().__init__(f"tracked input setup: {failure}: {path}")

    @classmethod
    def manifest_error(cls, path: str, error: BaseException) -> TrackedInputError:
        cause = error.__cause__ or error.__context__
        return cls(path, type(cause if isinstance(cause, ProjectPathError) else error).__name__)


class TrackedInputBinding(BaseModel):
    """Bind exact bytes inside an admitted non-secret tracked-input directory."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        # Safety-bound: diagnostics may echo only this closed, relative path grammar.
        parts = value.split("/")
        if (
            parts[0] not in {"configs", "contracts", "prompts", "evaluation-data"}
            or len(parts) < 2
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
        ):
            raise ValueError("tracked input must use a safe project-relative path")
        return value

    def read(self, root: Path) -> bytes:
        """Reject missing, linked, or changed inputs; never try another location."""
        try:
            current = root
            for part in Path(self.path).parts:
                current = current / part
                if current.is_symlink() or current.is_junction():
                    raise ValueError("tracked input links are forbidden")
            path = ProjectPaths(root).resolve(
                self.path, approved_directories=None, require_exists=True
            )
            data = path.read_bytes()
        except (OSError, ValueError, RuntimeError) as error:
            raise TrackedInputError(self.path, type(error).__name__) from error
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise TrackedInputError(self.path, "sha256_mismatch")
        return data


def manifest_input_path(root: Path, approved: str, binding: TrackedInputBinding | None) -> str:
    """Select only the configured binding, or the ordinary approved family path."""
    if binding is not None:
        if not binding.path.startswith("configs/"):
            raise TrackedInputError(binding.path, "manifest_requires_configs")
        binding.read(root)
        return binding.path
    return approved


def setup_detail(error: BaseException) -> dict[str, str]:
    """Expose typed path metadata only; never stringify arbitrary exceptions."""
    seen: set[int] = set()
    current: BaseException | None = error
    # Safety-bound: diagnostic traversal cannot follow an unbounded exception chain.
    while current is not None and id(current) not in seen and len(seen) < 16:
        seen.add(id(current))
        if isinstance(current, TrackedInputError):
            return {"exception_class": current.failure, "path": current.path}
        current = current.__cause__ or current.__context__
    return {"exception_class": type(error).__name__}
