"""Tracked requirement files never pin one package at two versions.

Evidence class: ``unit``. R2 WP12-B2d moved the ``tokenizers`` pin into
``requirements.txt`` (the correction service counts FLUX.2 Klein prompt tokens with it)
and kept the same pin in ``requirements-editor.txt``, which the editor image installs
before ``requirements.txt``. A duplicate pin is allowed only at the same public version;
a local version label (``+cpu``, ``+cu130``) names the same release for another platform.
"""

from __future__ import annotations

import re
from pathlib import Path

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;#]+)")


def _pins(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _PIN.match(line.strip())
        if match:
            name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
            pins[name] = match.group(2)
    return pins


def test_a_package_pinned_in_two_requirement_files_has_one_version(project_root: Path) -> None:
    seen: dict[str, tuple[str, str]] = {}
    conflicts = []
    files = sorted(project_root.glob("requirements*.txt"))
    assert {path.name for path in files} >= {"requirements.txt", "requirements-editor.txt"}
    for path in files:
        for name, version in _pins(path).items():
            public = version.split("+", 1)[0]
            if name in seen and seen[name][0] != public:
                conflicts.append((name, seen[name][1], path.name))
            seen.setdefault(name, (public, path.name))
    assert conflicts == []


def test_numpy_is_one_runtime_pin_shared_by_every_manifest(project_root: Path) -> None:
    # User decision 159c: the bounded-drift metrics import NumPy at runtime, so the
    # correction service's runtime manifest pins it. requirements-dev.txt includes the
    # runtime file instead of repeating the pin, and every platform lock that resolves
    # NumPy (editor, SAM 3) records the same version.
    runtime = _pins(project_root / "requirements.txt")
    assert "numpy" in runtime
    assert "numpy" not in _pins(project_root / "requirements-dev.txt")
    others = sorted(project_root.glob("requirements*.txt")) + sorted(
        project_root.glob("requirements*.lock")
    )
    versions = {
        path.name: pins["numpy"].split("+", 1)[0]
        for path in others
        if "numpy" in (pins := _pins(path))
    }
    assert {
        "requirements-editor-windows-cu130.lock",
        "requirements-sam3-windows-cu130.lock",
    } <= set(versions)
    assert set(versions.values()) == {runtime["numpy"]}


def test_the_correction_tokenizer_dependencies_are_runtime_pins(project_root: Path) -> None:
    runtime = _pins(project_root / "requirements.txt")
    editor = _pins(project_root / "requirements-editor.txt")
    assert {"tokenizers", "jinja2", "markupsafe"} <= set(runtime)
    assert editor["tokenizers"] == runtime["tokenizers"]
