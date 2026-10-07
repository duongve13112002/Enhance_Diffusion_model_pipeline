"""Shared test fixtures that keep test artifacts under the project root."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.metadata
import json
import os
import re
import stat
import warnings
from collections.abc import Callable, Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import hypothesis.configuration
import pytest
from hypothesis import settings

# Property-based tests (user decision 130). Hypothesis storage stays under the
# project-local `.tmp`. The default `ci` profile is derandomized and keeps no example
# database, so CI and local runs see the same examples. Reviewers hunting for bugs
# select the wider `explore` profile with `--hypothesis-profile=explore`.
hypothesis.configuration.set_hypothesis_home_dir(
    os.environ.get("HYPOTHESIS_STORAGE_DIRECTORY")
    or Path(__file__).resolve().parents[1] / ".tmp" / "hypothesis"
)
settings.register_profile("ci", derandomize=True, database=None, deadline=None)
settings.register_profile("explore", max_examples=2000, database=None, deadline=None)
settings.load_profile("ci")

# Modules that start real owned child processes under short lifecycle deadlines. CI runs
# them on one worker after the parallel phase, because two xdist workers on a 2-core
# runner made their reap and handshake deadlines expire (decision 118).
_SERIAL_LIFECYCLE_MODULES = frozenset(
    {
        "test_editor_process.py",
        "test_flux2_private_http.py",
        "test_gpu_lease.py",
        "test_linux_process_ownership.py",
        "test_sam3_process.py",
        "test_windows_atomic_job_launch.py",
    }
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.name in _SERIAL_LIFECYCLE_MODULES:
            item.add_marker(pytest.mark.serial_lifecycle)


@pytest.fixture
def linux_guardian_setup_failure(monkeypatch: pytest.MonkeyPatch):
    """Run the real guardian main/handshake with mocked kernel and Popen boundaries."""
    import socket
    import subprocess
    import sys

    import image_correction.linux_process_ownership as module

    real_socketpair = socket.socketpair

    def install(reason: str = "prctl_unavailable") -> None:
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
        pair = real_socketpair()
        monkeypatch.setattr(module.socket, "AF_UNIX", 1, raising=False)
        monkeypatch.setattr(module.socket, "SOCK_SEQPACKET", 5, raising=False)
        monkeypatch.setattr(module.socket, "socketpair", lambda *_a: pair)

        def popen(*_a, **_kw):
            def prctl(option, argument, *_rest):
                if option == module.PR_GET_CHILD_SUBREAPER:
                    argument._obj.value = 0 if reason == "subreaper_not_set" else 1
                return 0

            with monkeypatch.context() as context:
                context.setattr(module.socket, "socket", lambda **_kw: pair[1])
                context.setattr(
                    module.argparse.ArgumentParser,
                    "parse_args",
                    lambda _self: SimpleNamespace(
                        control_fd=pair[1].fileno(),
                        shutdown_seconds=0.17,
                        kill_seconds=0.29,
                        argv=json.dumps([sys.executable]),
                        lease_fds="[]",
                        deposit_fd=None,
                        lease_custody=False,
                    ),
                )
                if reason == "prctl_unavailable":

                    def unavailable(*_a, **_kw):
                        raise OSError("test-owned kernel denies prctl")

                    context.setattr(module.ctypes, "CDLL", unavailable)
                else:
                    context.setattr(
                        module.ctypes, "CDLL", lambda *_a, **_kw: SimpleNamespace(prctl=prctl)
                    )
                if reason == "worker_spawn_failed":
                    # Prerequisites pass; the guardian's own worker Popen fails.
                    def failing_worker(*_a, **_kw):
                        raise OSError("test-owned worker exec failure")

                    context.setattr(module, "_direct_children", lambda: ())
                    context.setattr(module.signal, "signal", lambda *_a: None)
                    context.setattr(module.subprocess, "Popen", failing_worker)
                else:
                    context.setattr(
                        module,
                        "_direct_children",
                        lambda: (_ for _ in ()).throw(PermissionError("test-owned procfs denied")),
                    )
                context.setattr(module, "_reap", lambda *_a: (True, 0))
                assert module.main() == 0
            return SimpleNamespace(
                pid=123,
                stdin=None,
                stdout=None,
                returncode=0,
                wait=lambda timeout=None: 0,
                poll=lambda: 0,
            )

        monkeypatch.setattr(subprocess, "Popen", popen)

    return install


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


_CURRENT_TEST_CLEANUPS: list[list[Callable[[], None]]] = []


@pytest.fixture(autouse=True)
def _test_teardown_tracker() -> Generator[None, None, None]:
    """Track active test execution to run registered fixture cleanups at teardown."""

    cleanups: list[Callable[[], None]] = []
    _CURRENT_TEST_CLEANUPS.append(cleanups)
    try:
        yield
    finally:
        if cleanups in _CURRENT_TEST_CLEANUPS:
            _CURRENT_TEST_CLEANUPS.remove(cleanups)
        for cleanup in reversed(cleanups):
            try:
                cleanup()
            except Exception as exc:
                warnings.warn(f"Fixture teardown cleanup failed: {exc}", stacklevel=2)


def register_test_cleanup(cleanup_fn: Callable[[], None]) -> bool:
    """Register a cleanup callback for the active test's teardown."""

    if _CURRENT_TEST_CLEANUPS:
        _CURRENT_TEST_CLEANUPS[-1].append(cleanup_fn)
        return True
    return False


def _restore_write_permission(path: Path) -> None:
    with contextlib.suppress(OSError):
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


def _safe_remove_entry(entry: Path) -> None:
    _restore_write_permission(entry)
    is_link = entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction())
    if is_link:
        try:
            entry.unlink()
        except OSError:
            try:
                os.rmdir(entry)
            except OSError:
                _restore_write_permission(entry)
                entry.unlink()
        return

    if entry.is_dir():
        try:
            with os.scandir(entry) as it:
                for child in list(it):
                    _safe_remove_entry(Path(child.path))
        except OSError:
            pass
        try:
            entry.rmdir()
        except OSError:
            _restore_write_permission(entry)
            entry.rmdir()
    else:
        try:
            entry.unlink()
        except OSError:
            _restore_write_permission(entry)
            entry.unlink()


def _safe_cleanup_fixture_dir(directory: Path, *, project_root: Path | None = None) -> None:
    """Safely delete a temporary test fixture directory at teardown.

    Enforces the following safety rules:
    - Never follows a junction or symlink while deleting (unlinks link only).
    - Restores write permission on read-only entries before deleting.
    - If deletion fails, warns rather than failing the test.
    - Never deletes anything outside the fixture's own directory under .tmp/tests.
    """

    try:
        dir_path = Path(directory).resolve()
        if project_root is not None:
            tests_tmp = (Path(project_root) / ".tmp" / "tests").resolve()
            try:
                rel = dir_path.relative_to(tests_tmp)
                if rel == Path(".") or str(rel).startswith(".."):
                    warnings.warn(
                        f"Refusing to delete directory outside .tmp/tests: {dir_path}",
                        stacklevel=2,
                    )
                    return
            except ValueError:
                warnings.warn(
                    f"Refusing to delete directory outside .tmp/tests: {dir_path}",
                    stacklevel=2,
                )
                return
        else:
            parts = dir_path.parts
            if ".tmp" not in parts or "tests" not in parts:
                warnings.warn(
                    f"Refusing to delete directory not in .tmp/tests: {dir_path}",
                    stacklevel=2,
                )
                return

        is_link = dir_path.is_symlink() or (
            hasattr(dir_path, "is_junction") and dir_path.is_junction()
        )
        if not dir_path.exists() and not is_link:
            return

        _safe_remove_entry(dir_path)
        if dir_path.exists():
            warnings.warn(
                f"Temporary fixture directory still exists after cleanup: {dir_path}",
                stacklevel=2,
            )
    except Exception as exc:
        warnings.warn(
            f"Failed to cleanup temporary fixture directory {directory}: {exc}",
            stacklevel=2,
        )


@pytest.fixture
def project_tmp(project_root: Path, request: pytest.FixtureRequest) -> Generator[Path, None, None]:
    """Create a per-test directory below the ignored project-local temporary root."""

    node_digest = hashlib.sha256(request.node.nodeid.encode("utf-8")).hexdigest()[:12]
    path = project_root / ".tmp" / "tests" / f"{node_digest}-{uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    try:
        yield path
    finally:
        _safe_cleanup_fixture_dir(path, project_root=project_root)
