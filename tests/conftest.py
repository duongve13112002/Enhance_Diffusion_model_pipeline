"""Shared test fixtures that keep test artifacts under the project root."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest


@pytest.fixture
def stub_served_runtime_metadata(
    monkeypatch: pytest.MonkeyPatch, project_root: Path
) -> dict[str, str | None]:
    """Test double for editor distribution versions and pinned PEP 610 Git installs."""

    import image_correction.images_edit_served_evidence as served

    real_version = importlib.metadata.version
    real_distribution = importlib.metadata.distribution
    real_versions: dict[str, str | None] = {}
    for name in served.SERVED_RUNTIME_DISTRIBUTIONS:
        try:
            real_versions[name] = real_version(name)
        except importlib.metadata.PackageNotFoundError:
            real_versions[name] = None
    pinned = {}
    for name, filename in (
        ("weellm", "requirements-flux-private-eval.txt"),
        ("diffusers", "requirements-editor.txt"),
    ):
        requirement = (project_root / filename).read_text(encoding="utf-8")
        matches = re.findall(
            rf"(?m)^{name}\s*@\s*git\+(https://\S+)@([0-9a-f]{{40}})\s*$", requirement
        )
        assert len(matches) == 1
        pinned[name] = matches[0]

    def version(name: str) -> str:
        if name not in served.SERVED_RUNTIME_DISTRIBUTIONS:
            return real_version(name)
        if name == "diffusers":
            return "0.41.0.dev0"
        if name == "weellm":
            return "0.1.0"
        return "9.8.7"

    def distribution(name: str) -> Any:
        if name not in pinned:
            return real_distribution(name)
        url, commit = pinned[name]
        direct_url = json.dumps({"url": url, "vcs_info": {"vcs": "git", "commit_id": commit}})
        return SimpleNamespace(version=version(name), read_text=lambda _file: direct_url)

    monkeypatch.setattr(served.importlib.metadata, "version", version)
    monkeypatch.setattr(served.importlib.metadata, "distribution", distribution)
    return real_versions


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
