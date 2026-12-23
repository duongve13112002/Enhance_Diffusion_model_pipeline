"""CPU tests: qualification parents bind the precision owner to their owned process tree.

On Windows the venv ``python.exe`` is a launcher, so the interpreter reporting the
precision marker has a different PID than the Popen handle; it is still in the job.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.editor_smoke as editor_smoke
import image_correction.flux2_smoke as flux_smoke
from image_correction.resources import precision_owner_in_tree
from tests.support.precision import labelled_owner_marker
from tests.support.qualification import TEST_QUALIFICATION

POPEN_PID = 100
LAUNCHED_INTERPRETER_PID = 200
FOREIGN_PID = 300


class _ReachedAfterOwnershipError(Exception):
    """Raised by a test double once the ownership check has been passed."""


class _Child:
    """Labelled test double: alive for ``alive_polls`` polls, then exited with status 0."""

    pid = POPEN_PID
    alive_polls = 1

    def __init__(self) -> None:
        self._polls = 0

    def poll(self) -> int | None:
        self._polls += 1
        return None if self._polls <= self.alive_polls else 0

    def wait(self, timeout: float) -> int:
        return 0


def _install_platform(module: Any, monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    monkeypatch.setattr(module.sys, "platform", platform)
    tree = (POPEN_PID, LAUNCHED_INTERPRETER_PID)

    class Job:
        def spawn_project_python(self, **_kwargs: object) -> _Child:
            return _Child()

        def process_ids(self) -> tuple[int, ...]:
            return tree

        def terminate(self) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(module, "WindowsJob", Job)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *_a, **_k: _Child())
    monkeypatch.setattr(module, "linux_process_group_ids", lambda leader: (leader, tree[1]))
    monkeypatch.setattr(module, "_creation_flags", lambda: 0)
    monkeypatch.setattr(module, "project_editor_python", lambda root: root / "python")
    monkeypatch.setattr(module, "project_editor_environment", lambda _config: {})
    monkeypatch.setattr(module, "_write_new_json", lambda *_a: None)
    monkeypatch.setattr(module, "_launch_payload", lambda *_a: {})

    def reached(*_args: object, **_kwargs: object) -> bool:
        raise _ReachedAfterOwnershipError

    monkeypatch.setattr(module, "_resources_returned", reached)


def _run_flux(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, platform: str, owner: int
) -> None:
    _install_platform(flux_smoke, monkeypatch, platform)
    marker = labelled_owner_marker(False, "flux2_smoke", owner)
    monkeypatch.setattr(flux_smoke, "_process_tree_rss_bytes", lambda _ids: None)
    monkeypatch.setattr(flux_smoke, "_gpu_sample", lambda _backend: SimpleNamespace())
    monkeypatch.setattr(
        flux_smoke, "_read_json", lambda *_a: SimpleNamespace(precision_owner=marker)
    )
    plan = SimpleNamespace(
        project_root=project_tmp,
        output_directory=project_tmp,
        timeout_seconds=5.0,
        backend=SimpleNamespace(allow_tf32=False, ram_budget_bytes=1 << 30),
        qualification=TEST_QUALIFICATION,
    )
    runner = flux_smoke.SubprocessFlux2QualificationRunner(
        plan,  # type: ignore[arg-type]
        SimpleNamespace(shutdown_seconds=0.1, kill_seconds=0.1),  # type: ignore[arg-type]
    )
    try:
        runner._run_generation(("empty",), SimpleNamespace())  # type: ignore[arg-type]
    finally:
        runner.close()


def _run_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, platform: str, owner: int
) -> None:
    _install_platform(editor_smoke, monkeypatch, platform)
    marker = labelled_owner_marker(False, "editor_smoke", owner)
    monkeypatch.setattr(editor_smoke, "_process_rss_bytes", lambda _pid: None)
    monkeypatch.setattr(editor_smoke, "_gpu_board_samples", lambda _backend: ())
    monkeypatch.setattr(
        editor_smoke,
        "_read_json_new_contract",
        lambda *_a: SimpleNamespace(precision_owner=marker),
    )
    plan = SimpleNamespace(
        project_root=project_tmp,
        output_directory=project_tmp,
        timeout_seconds=5.0,
        backend=SimpleNamespace(allow_tf32=False),
        qualification=TEST_QUALIFICATION,
    )
    runner = editor_smoke.SubprocessQualificationRunner(
        plan,  # type: ignore[arg-type]
        SimpleNamespace(
            backend=SimpleNamespace(device="cpu", gpu_id=None),
            shutdown_seconds=0.1,
            kill_seconds=0.1,
        ),  # type: ignore[arg-type]
    )
    runner.run()


_RUNNERS: dict[str, tuple[Callable[..., None], type[Exception]]] = {
    "flux": (_run_flux, flux_smoke.Flux2QualificationError),
    "editor": (_run_editor, editor_smoke.EditorLiveSmokeError),
}


@pytest.mark.parametrize("runner", sorted(_RUNNERS))
@pytest.mark.parametrize("platform", ["win32", "linux"])
@pytest.mark.parametrize("owner", [POPEN_PID, LAUNCHED_INTERPRETER_PID])
def test_owner_inside_owned_tree_is_accepted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, runner: str, platform: str, owner: int
) -> None:
    run, _error = _RUNNERS[runner]
    with pytest.raises(_ReachedAfterOwnershipError):
        run(project_tmp, monkeypatch, platform, owner)


@pytest.mark.parametrize("runner", sorted(_RUNNERS))
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_owner_outside_owned_tree_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, runner: str, platform: str
) -> None:
    run, error = _RUNNERS[runner]
    with pytest.raises(error, match="outside the child tree"):
        run(project_tmp, monkeypatch, platform, FOREIGN_PID)


@pytest.mark.parametrize("runner", sorted(_RUNNERS))
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_child_exiting_before_first_poll_binds_only_the_popen_pid(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, runner: str, platform: str
) -> None:
    run, error = _RUNNERS[runner]
    monkeypatch.setattr(_Child, "alive_polls", 0)
    with pytest.raises(_ReachedAfterOwnershipError):
        run(project_tmp, monkeypatch, platform, POPEN_PID)
    # An unobserved tree member is never trusted after the fact (fail closed).
    (project_tmp / "late").mkdir()
    with pytest.raises(error, match="outside the child tree"):
        run(project_tmp / "late", monkeypatch, platform, LAUNCHED_INTERPRETER_PID)


@pytest.mark.parametrize(
    ("process_id", "expected"),
    [(200, True), (300, False), (True, False), ("200", False), (None, False), (200.0, False)],
)
def test_precision_owner_in_tree_requires_exact_int_member(
    process_id: object, expected: bool
) -> None:
    assert precision_owner_in_tree({"process_id": process_id}, {100, 200}) is expected
    assert precision_owner_in_tree({}, {100, 200}) is False
    # bool is an int subclass: True must not match PID 1 (review F2).
    assert precision_owner_in_tree({"process_id": True}, {1}) is False
