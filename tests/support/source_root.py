"""The ``src`` tree under test, with or without a harness-provided ``PYTHONPATH``."""

from __future__ import annotations

import os
from pathlib import Path

REPOSITORY_SOURCE = Path(__file__).resolve().parents[2] / "src"


def source_root() -> Path:
    """First ``PYTHONPATH`` entry when the harness sets it, else this checkout's ``src``.

    Agent worktrees export ``PYTHONPATH``; CI installs the checkout editable and exports
    nothing, so tests must not index ``os.environ["PYTHONPATH"]``.
    """

    configured = os.environ.get("PYTHONPATH", "").split(os.pathsep)[0]
    return Path(configured).resolve() if configured else REPOSITORY_SOURCE


def source_environment() -> dict[str, str]:
    """Child environment that pins ``PYTHONPATH`` to the source under test."""

    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(source_root())
    return environment
