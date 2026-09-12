"""Shared test fixtures that keep test artifacts under the project root."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def project_root() -> Path:
    """Return the resolved repository root without depending on the process CWD."""

    return Path(__file__).resolve().parents[1]


@pytest.fixture
def project_tmp(project_root: Path, request: pytest.FixtureRequest) -> Path:
    """Create a per-test directory below the ignored project-local temporary root."""

    node_digest = hashlib.sha256(request.node.nodeid.encode("utf-8")).hexdigest()[:12]
    path = project_root / ".tmp" / "tests" / f"{node_digest}-{uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path
