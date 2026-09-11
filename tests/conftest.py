"""Shared test fixtures that keep test artifacts under the project root."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def project_root() -> Path:
    """Return the resolved repository root without depending on the process CWD."""

    return Path(__file__).resolve().parents[1]


@pytest.fixture
def project_tmp(project_root: Path, request: pytest.FixtureRequest) -> Path:
    """Create a per-test directory below the ignored project-local temporary root."""

    safe_name = request.node.nodeid.replace("/", "_").replace("\\", "_").replace(":", "_")
    path = project_root / ".tmp" / "tests" / safe_name
    path.mkdir(parents=True, exist_ok=True)
    return path
