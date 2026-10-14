"""One source tree per process tree: a project child runs its parent's code.

The venv's editable install points at one checkout. A parent started from another tree
(a worktree on ``PYTHONPATH``) would otherwise spawn children that import the install's
tree, and any contract difference between the two fails opaquely (R3 SAM count run,
2026-10-14: every request failed as HTTP 500). Every launcher of a project-Python child
merges ``child_origin_environment()`` into the child's environment; every dedicated child
entry point refuses to run unless it imports from the parent's package root.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

# Protocol-bound: the variable naming the parent's package root to a project child.
PARENT_PACKAGE_ROOT: Final = "IMAGE_CORRECTION_PARENT_PACKAGE_ROOT"


class ProcessOriginError(RuntimeError):
    """A project child imports another ``image_correction`` than its parent."""

    code = "setup_required"


def package_root() -> Path:
    """The directory this process imported ``image_correction`` from."""

    return Path(__file__).resolve().parents[1]


def child_origin_environment() -> dict[str, str]:
    """The environment entries that make a child import this process's package root."""

    root = str(package_root())
    return {"PYTHONPATH": root, PARENT_PACKAGE_ROOT: root}


def require_parent_origin(environment: Mapping[str, str] | None = None) -> Path:
    """This child's package root, refused unless it is the one its parent named."""

    values = os.environ if environment is None else environment
    expected = values.get(PARENT_PACKAGE_ROOT)
    if not expected:
        raise ProcessOriginError("the parent did not name its package root")
    actual = package_root()
    if Path(expected).resolve() != actual:
        raise ProcessOriginError(
            f"child imports image_correction from {actual}, its parent from {expected}"
        )
    return actual


def child_origin_refusal(*, required: bool = True) -> int | None:
    """Exit status 2, with one named line on stderr, when this child must not run.

    ``required=False`` is for entry points people also run directly (the CLI): those check
    only when a project parent named its package root.
    """

    if not required and PARENT_PACKAGE_ROOT not in os.environ:
        return None
    try:
        require_parent_origin()
    except ProcessOriginError as error:
        print(f"process_origin_refused: {error}", file=sys.stderr, flush=True)
        return 2
    return None


__all__ = [
    "PARENT_PACKAGE_ROOT",
    "ProcessOriginError",
    "child_origin_environment",
    "child_origin_refusal",
    "package_root",
    "require_parent_origin",
]
