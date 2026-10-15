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
_INCLUDE = re.compile(r"^-r\s+(\S+)$")
# R3-E2 (decision 160a): requirement files of a separate project-local environment. They
# may pin another version than the shared .venv files (EmbeddingGemma 2 needs
# transformers 5.19.0), but never two versions inside their own ``-r`` include closure.
_SEPARATE_ENVIRONMENT_FILES = frozenset(
    {"requirements-embedding-gemma2.txt", "requirements-embedding-gemma2-dev.txt"}
)


# R3-OCR-READERS (decision 364): each reader runs in its own venv with a runtime that
# conflicts with the shared .venv (Surya needs transformers 4.57.6 and pillow<11). These
# files are standalone, do not include requirements.txt (workers never import the
# package) and pin each package once.
_STANDALONE_ENVIRONMENT_FILES = frozenset(
    {"requirements-ocr-surya.txt", "requirements-ocr-paddle.txt"}
)


def _pins(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _PIN.match(line.strip())
        if match:
            name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
            pins[name] = match.group(2)
    return pins


def _include_closure(path: Path) -> list[Path]:
    """``path`` and every file it includes with ``-r``, depth first, each once."""

    ordered: list[Path] = []
    stack = [path]
    while stack:
        current = stack.pop()
        if current in ordered:
            continue
        ordered.append(current)
        for line in current.read_text(encoding="utf-8").splitlines():
            match = _INCLUDE.match(line.strip())
            if match:
                included = (current.parent / match.group(1)).resolve()
                assert included.parent == path.parent.resolve(), included
                stack.append(included)
    return ordered


def _conflicts(files: list[Path]) -> list[tuple[str, str, str]]:
    seen: dict[str, tuple[str, str]] = {}
    conflicts = []
    for path in files:
        for name, version in _pins(path).items():
            public = version.split("+", 1)[0]
            if name in seen and seen[name][0] != public:
                conflicts.append((name, seen[name][1], path.name))
            seen.setdefault(name, (public, path.name))
    return conflicts


def test_a_package_pinned_in_two_requirement_files_has_one_version(project_root: Path) -> None:
    files = sorted(project_root.glob("requirements*.txt"))
    assert {path.name for path in files} >= {"requirements.txt", "requirements-editor.txt"}
    separate = _SEPARATE_ENVIRONMENT_FILES | _STANDALONE_ENVIRONMENT_FILES
    shared = [path for path in files if path.name not in separate]
    assert _conflicts(shared) == []


def test_a_standalone_reader_environment_pins_each_package_once(project_root: Path) -> None:
    files = {path.name for path in project_root.glob("requirements*.txt")}
    assert files >= _STANDALONE_ENVIRONMENT_FILES
    for name in sorted(_STANDALONE_ENVIRONMENT_FILES):
        path = project_root / name
        closure = _include_closure(path)
        assert closure == [path.resolve()], f"{name} must not include another file"
        lines = [_PIN.match(line.strip()) for line in path.read_text("utf-8").splitlines()]
        names = [re.sub(r"[-_.]+", "-", m.group(1)).lower() for m in lines if m]
        assert len(names) == len(set(names)), name


def test_a_separate_environment_pins_one_version_in_its_own_closure(
    project_root: Path,
) -> None:
    files = {path.name for path in project_root.glob("requirements*.txt")}
    assert files >= _SEPARATE_ENVIRONMENT_FILES
    for name in sorted(_SEPARATE_ENVIRONMENT_FILES):
        closure = _include_closure(project_root / name)
        assert (project_root / "requirements.txt").resolve() in closure, name
        assert _conflicts(closure) == [], name


def test_the_include_closure_reports_a_conflict(project_tmp: Path) -> None:
    (project_tmp / "base.txt").write_text("transformers==5.17.0\n", encoding="utf-8")
    (project_tmp / "extra.txt").write_text("-r base.txt\ntransformers==5.19.0\n", encoding="utf-8")
    closure = _include_closure(project_tmp / "extra.txt")
    assert [path.name for path in closure] == ["extra.txt", "base.txt"]
    assert _conflicts(closure) == [("transformers", "extra.txt", "base.txt")]


def test_the_correction_tokenizer_dependencies_are_runtime_pins(project_root: Path) -> None:
    runtime = _pins(project_root / "requirements.txt")
    editor = _pins(project_root / "requirements-editor.txt")
    assert {"tokenizers", "jinja2", "markupsafe"} <= set(runtime)
    assert editor["tokenizers"] == runtime["tokenizers"]


def test_numpy_is_a_runtime_pin_for_the_preservation_metric(project_root: Path) -> None:
    runtime = _pins(project_root / "requirements.txt")
    assert runtime["numpy"] == "2.5.3"
    assert _pins(project_root / "requirements-dino.txt")["numpy"] == runtime["numpy"]
    # The dev profile includes the runtime file, so it must not pin another numpy.
    assert (
        _pins(project_root / "requirements-dev.txt").get("numpy", runtime["numpy"])
        == runtime["numpy"]
    )
