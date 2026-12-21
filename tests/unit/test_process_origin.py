"""One source tree per process tree: project children run their parent's code."""

from __future__ import annotations

import ast
import importlib
import io
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import image_correction
import image_correction.process_origin as origin
from image_correction.process_origin import (
    PARENT_PACKAGE_ROOT,
    ProcessOriginError,
    child_origin_environment,
    child_origin_refusal,
    package_root,
    require_parent_origin,
)

SOURCE = Path(image_correction.__file__).resolve().parent
# Operator scripts launch project children too (the count-set generator starts editor-serve).
SCRIPTS = SOURCE.parents[1] / "scripts"
# A project-Python child launch: ``"-m", "image_correction[.module]"`` in an argv list.
_SPAWN = re.compile(r'"-m",\s*"(image_correction(?:\.[a-z0-9_]+)?)"')
# The environment builders that pin a child (each merges ``child_origin_environment``).
_PINNING_BUILDERS = (
    "child_origin_environment",
    "project_editor_environment",
    "project_worker_environment",
    "acquisition_child_environment",
)
# Remote host code (``vast_remote`` and ``vast_remote_session`` run these modules over SSH in
# the remote checkout): another machine and deployment, not a child of this process tree.
_REMOTE = {
    "vast_remote": {"image_correction.vast_host"},
    "vast_remote_session": {
        "image_correction.vast_host",
        "image_correction.vast_transfer_stage",
        "image_correction.vast_evidence_pull",
    },
}
# Modules that only compare a host-profile step's argv and start no process themselves
# (``vast_transfer_stage`` validates the place-transfer step that the host plan runs).
_ARGV_CHECK_ONLY = {"vast_transfer_stage": {"image_correction.vast_flow_profile"}}


def _starts_no_process(text: str) -> bool:
    """No ``subprocess`` import, ``os.exec*``/``os.spawn*``/``os.posix_spawn*`` or
    ``create_subprocess*`` call."""

    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] == "subprocess" for alias in node.names):
                return False
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "subprocess":
                return False
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("create_subprocess"):
                return False
            if (
                isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and (
                    node.attr.startswith("exec")
                    or node.attr.startswith("spawn")
                    or node.attr.startswith("posix_spawn")
                )
            ):
                return False
    return True


# Children that refuse another origin by their own launch check (both bind the parent's
# package root: a launch field, and the exact ``PYTHONPATH`` the launcher set).
_OWN_CHECK = {
    "image_correction.sam3_worker": 'launch["package_root"]',
    "image_correction.b3_cluster_smoke": 'os.environ["PYTHONPATH"]',
}


def test_child_environment_names_this_process_package_root() -> None:
    assert package_root() == SOURCE.parent
    assert child_origin_environment() == {
        "PYTHONPATH": str(SOURCE.parent),
        PARENT_PACKAGE_ROOT: str(SOURCE.parent),
    }


def test_parent_origin_is_required_and_must_match(project_tmp: Path) -> None:
    assert require_parent_origin(child_origin_environment()) == SOURCE.parent
    with pytest.raises(ProcessOriginError, match="did not name"):
        require_parent_origin({})
    with pytest.raises(ProcessOriginError, match="did not name"):
        require_parent_origin({PARENT_PACKAGE_ROOT: ""})
    with pytest.raises(ProcessOriginError, match="its parent from"):
        require_parent_origin({PARENT_PACKAGE_ROOT: str(project_tmp)})
    assert ProcessOriginError("x").code == "setup_required"


def test_refusal_is_exit_two_with_one_named_line(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = io.StringIO()
    monkeypatch.setattr(origin.sys, "stderr", log)
    monkeypatch.delenv(PARENT_PACKAGE_ROOT, raising=False)
    assert child_origin_refusal(required=False) is None
    assert child_origin_refusal() == 2
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(project_tmp))
    assert child_origin_refusal(required=False) == 2
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(SOURCE.parent))
    assert child_origin_refusal() is None
    lines = log.getvalue().splitlines()
    assert len(lines) == 2 and all(line.startswith("process_origin_refused: ") for line in lines)


def _child(environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from image_correction.process_origin import child_origin_refusal, "
            "package_root; print(package_root()); sys.exit(child_origin_refusal() or 0)",
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )


def test_real_child_imports_the_parent_root_and_refuses_another(project_tmp: Path) -> None:
    base = {
        name: os.environ[name]
        for name in ("SystemRoot", "SYSTEMROOT", "PATH")
        if name in os.environ
    }
    base.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    pinned = _child({**base, **child_origin_environment()})
    assert pinned.returncode == 0, pinned.stderr
    assert Path(pinned.stdout.strip()) == SOURCE.parent
    other = _child({**base, **child_origin_environment(), PARENT_PACKAGE_ROOT: str(project_tmp)})
    assert other.returncode == 2
    assert other.stderr.startswith("process_origin_refused: ")


def _sources() -> dict[str, str]:
    found = {path.stem: path.read_text(encoding="utf-8") for path in SOURCE.glob("*.py")}
    for path in sorted(SCRIPTS.rglob("*.py")):
        key = "scripts/" + path.relative_to(SCRIPTS).with_suffix("").as_posix()
        found[key] = path.read_text(encoding="utf-8")
    return found


def test_every_project_child_launcher_pins_the_child_origin() -> None:
    """Sweep guard: a module or operator script that launches ``-m image_correction...``
    builds the child's environment with a pinning builder (or is remote host code, named
    above)."""

    sources = _sources()
    launchers = {stem: _SPAWN.findall(text) for stem, text in sources.items()}
    launchers = {stem: found for stem, found in launchers.items() if found}
    assert {
        "sam3_process",
        "editor_process",
        "wp8_live_process",
        "scripts/r3_e2e/generate_count_sets",
    } <= set(launchers)
    # The argv-check-only exemption below is not vacuous: a real launcher is detected.
    assert not _starts_no_process(sources["sam3_process"])
    for stem, spawned in launchers.items():
        if stem in _REMOTE:
            assert set(spawned) == _REMOTE[stem], stem
            continue
        if stem in _ARGV_CHECK_ONLY:
            assert set(spawned) == _ARGV_CHECK_ONLY[stem], stem
            assert _starts_no_process(sources[stem]), stem
            continue
        assert any(name in sources[stem] for name in _PINNING_BUILDERS), stem
    for builder in ("project_editor_environment", "project_worker_environment"):
        owner = next(stem for stem, text in sources.items() if f"def {builder}(" in text)
        assert "child_origin_environment()" in sources[owner], owner
    assert "child_origin_environment()" in sources["qwen21_acquisition"]


def test_every_spawned_project_module_refuses_another_origin() -> None:
    """Sweep guard: every module launched as a project child checks its origin."""

    sources = _sources()
    spawned = {
        module
        for stem, text in sources.items()
        if stem not in _REMOTE and stem not in _ARGV_CHECK_ONLY
        for module in _SPAWN.findall(text)
    }
    assert "image_correction.editor_worker" in spawned
    for module in sorted(spawned):
        stem = "__main__" if module == "image_correction" else module.split(".", 1)[1]
        text = sources[stem]
        guard = _OWN_CHECK.get(module)
        if guard is not None:
            assert guard in text, module
        else:
            assert "child_origin_refusal(" in text or "require_parent_origin()" in text, module


@pytest.mark.parametrize("module", ["image_correction.dino_server", "image_correction.ocr_server"])
def test_a_harness_spawned_server_front_refuses_another_origin_before_parsing(
    module: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cold-start harness starts these fronts; another origin ends them with exit 2."""

    front = importlib.import_module(module)
    log = io.StringIO()
    monkeypatch.setattr(origin.sys, "stderr", log)
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(project_tmp))
    assert front.main([]) == 2
    assert log.getvalue().startswith("process_origin_refused: ")
    # Run directly by an operator (no parent named): the argument parser answers instead.
    monkeypatch.delenv(PARENT_PACKAGE_ROOT, raising=False)
    with pytest.raises(SystemExit) as parsed:
        front.main([])
    assert parsed.value.code == 2
