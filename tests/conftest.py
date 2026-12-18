"""Shared test fixtures that keep test artifacts under the project root."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import sys
import warnings
from collections.abc import Callable, Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import hypothesis.configuration
import pytest
from hypothesis import settings

from tests.fixture_cleanup import (
    OwnedFixtureDirectory,
    fixture_root_for,
    fixture_root_scope,
    resolve_configured_basetemp,
)
from tests.support.ci_heartbeat import INTERVAL_VARIABLE, Heartbeat, parse_interval
from tests.support.precision import rebind_loaded_module_attributes
from tests.support.pytest_safety import faulthandler_timeout_refusal, rearm_stall_timer

# The running process's heartbeat (zero or one entry); empty unless CI_HEARTBEAT_SECONDS is set.
_HEARTBEAT: list[Heartbeat] = []
_FIXTURE_ROOT_SCOPES: list[Any] = []
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]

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


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Refuse delayed traceback timers before any test protocol can arm one."""
    # Safety boundary: delayed faulthandler timers crash Windows CPython 3.12.10. Linux has no
    # such crash, so only Windows refuses; the Linux CI uses the timer to name a stalled test.
    # Keep synchronous -X faulthandler enabled everywhere; bound waits inside the tests.
    refusal = faulthandler_timeout_refusal(config.getini("faulthandler_timeout"), sys.platform)
    if refusal is not None:
        raise pytest.UsageError(refusal)
    # CI diagnostics only (R3-CI-FIX7): a liveness line per interval from the controller and from
    # each xdist worker; the descriptor is duplicated now, before pytest captures fd 2 for tests.
    try:
        interval = parse_interval(os.environ.get(INTERVAL_VARIABLE))
    except ValueError as error:
        raise pytest.UsageError(str(error)) from None
    if interval > 0 and sys.__stderr__ is not None:
        worker = getattr(config, "workerinput", {}).get("workerid", "main")
        _HEARTBEAT.append(Heartbeat(interval, worker, os.dup(sys.__stderr__.fileno())))
        _HEARTBEAT[0].start()


@pytest.hookimpl(trylast=True)
def pytest_exception_interact(node: object) -> None:
    """Keep the stall timer running through the teardown of a failed test (R3-CI-FIX10)."""
    rearm_stall_timer(node)


def pytest_unconfigure(config: pytest.Config) -> None:
    while _HEARTBEAT:
        _HEARTBEAT.pop().close()
    while _FIXTURE_ROOT_SCOPES:
        _FIXTURE_ROOT_SCOPES.pop().__exit__(None, None, None)


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Bind the task basetemp before collection-time fixture helpers can allocate."""
    if session.config.option.basetemp is None:
        raise pytest.UsageError("an explicit project-local --basetemp is required")
    factory = session.config._tmp_path_factory
    # The pyproject default is relative; pytest joins it to its start directory, so do the same.
    try:
        fixture_root = resolve_configured_basetemp(
            session.config.option.basetemp, session.config.invocation_params.dir
        )
    except ValueError as error:
        raise pytest.UsageError(str(error)) from None
    scope = fixture_root_scope(REPOSITORY_ROOT, fixture_root=fixture_root)
    scope.__enter__()
    try:
        # The bound root must be the directory pytest allocates in, or the two would diverge.
        if factory.getbasetemp() != fixture_root:
            raise pytest.UsageError("the fixture root differs from pytest's resolved --basetemp")
    except BaseException:
        scope.__exit__(*sys.exc_info())
        raise
    _FIXTURE_ROOT_SCOPES.append(scope)
    # Test modules may segment prompts at import time, before any fixture runs.
    from image_correction import prompt_segments

    prompt_segments.bind_declared_kind_keys(_committed_declared_kind_keys())


def pytest_runtest_logstart(nodeid: str, location: object) -> None:
    for heartbeat in _HEARTBEAT:
        heartbeat.test_started(nodeid)


def pytest_runtest_logfinish(nodeid: str, location: object) -> None:
    for heartbeat in _HEARTBEAT:
        heartbeat.test_finished()


@functools.lru_cache(maxsize=1)
def _committed_declared_kind_keys() -> dict[str, str]:
    """The committed profile's ``correction.declared_kind_keys`` (the one table, never a copy)."""
    import yaml

    text = (REPOSITORY_ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8")
    keys = yaml.safe_load(text)["correction"]["declared_kind_keys"]
    assert isinstance(keys, dict)
    return keys


@pytest.fixture(autouse=True)
def declared_kind_keys_are_bound() -> Generator[None, None, None]:
    """Prompt segmentation reads the profile's key map, bound when a profile loads (decision 589).

    Unit tests build envelopes without loading a profile, so bind the committed map before each
    test and restore the previous binding after it (a test that loads another profile or unbinds
    it never leaks into the next one).
    """

    from image_correction import prompt_segments

    previous = prompt_segments._declared_kind_keys
    prompt_segments.bind_declared_kind_keys(_committed_declared_kind_keys())
    yield
    prompt_segments._declared_kind_keys = previous


@pytest.fixture(autouse=True)
def gemini_job_binding_is_test_local() -> Generator[None, None, None]:
    """No test leaves a Gemini job admission in the worker's main context.

    A synchronous ``GeminiVlmProvider.admission_refusal`` binds the job in the calling context.
    In a pytest worker that is the worker's main context, which a later ``asyncio.run`` copies,
    so a test that expects "no admission reached this task" could ride on an earlier test's
    binding. Only a module that a test already imported can hold a binding.
    """

    yield
    module = sys.modules.get("image_correction.gemini_vlm_provider")
    if module is not None:
        module._JOB_BINDING.set(None)


@pytest.fixture(autouse=True)
def labelled_precision_unit_ownership(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
):
    """Explicit owned-process simulation for old unit doubles; never fresh entrypoint probes."""
    selected = {
        "test_r3_precision.py",
        "test_r3_precision_a2.py",
        "test_r3_precision_fix1.py",
        "test_local_editor.py",
        "test_flux2_editor.py",
        "test_qwen21_editor.py",
        "test_qwen21_qualification.py",
        "test_qwen_condition_size.py",
        "test_image_generation.py",
        "test_image_generation_fix_round.py",
        "test_flux2_multireference.py",
        "test_flux2_per_reference_hook.py",
        "test_flux2_generation.py",
        "test_flux2_generation_a2.py",
        "test_flux_global_listener_admission.py",
        "test_flux2_global_edit_listener_exercise.py",
        "test_reference_generation.py",
        "test_images_edit_transport.py",
        "test_editor_safetensors.py",
        "test_editor_smoke.py",
        "test_runtime_pins.py",
        "test_weellm_runtime_pin.py",
        "test_sam3_adapter.py",
        "test_sam3_worker.py",
        "test_qwen_embedding_backend.py",
        "test_embedding_gemma2_backend.py",
        "test_editor_step_telemetry.py",
        "test_r3a1_prompt_settings.py",
        "test_editor_smoke_validation.py",
    }
    if request.path.name not in selected:
        yield
        return

    import image_correction.resources as resources

    for name, value in {
        "_TF32_OWNER": None,
        "_TF32_STARTED": False,
        "_TF32_POISONED": False,
        "_TF32_BASELINE": None,
        "_TF32_ACTIVE": None,
        "_TF32_LEASES": set(),
        "_TF32_USERS": 0,
        "_TF32_POLICY": None,
        "_TF32_TORCH": None,
    }.items():
        monkeypatch.setattr(resources, name, value)
    original = resources.torch_tf32_scope
    original_require = resources.require_owned_torch_precision

    def owned_scope(torch: Any, policy: bool):
        owner = resources._TF32_OWNER
        if owner is None or (
            owner.torch is not torch and not resources._TF32_STARTED and not resources._TF32_LEASES
        ):
            resources._TF32_OWNER = (
                None  # Switch the unused labelled virtual process, not production state.
            )
            if isinstance(torch, SimpleNamespace) and not hasattr(
                torch, "get_float32_matmul_precision"
            ):
                torch.get_float32_matmul_precision = lambda: (
                    "highest"
                )  # Labelled legacy-state double.
            resources.initialize_owned_torch_precision((policy,), "cli", torch=torch)
        return original(torch, policy)

    def owned_require(torch: Any, policy: bool | None = None):
        selected = False if policy is None else policy
        owner = resources._TF32_OWNER
        if owner is None or (
            owner.torch is not torch and not resources._TF32_STARTED and not resources._TF32_LEASES
        ):
            resources._TF32_OWNER = None
            if isinstance(torch, SimpleNamespace) and not hasattr(
                torch, "get_float32_matmul_precision"
            ):
                torch.get_float32_matmul_precision = lambda: "highest"
            resources.initialize_owned_torch_precision((selected,), "cli", torch=torch)
        return original_require(torch, policy)

    rebind_loaded_module_attributes(
        monkeypatch,
        {
            "torch_tf32_scope": (original, owned_scope),
            "require_owned_torch_precision": (original_require, owned_require),
        },
    )
    yield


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
        for index, active in enumerate(_CURRENT_TEST_CLEANUPS):
            if active is cleanups:
                del _CURRENT_TEST_CLEANUPS[index]
                break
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


def _remove_project_tmp(path: Path) -> None:
    """Remove one test-owned scratch directory; tolerate an owner removing it first."""

    if path.exists():
        shutil.rmtree(path)


# Filesystem functions that directory ownership checks and `shutil.rmtree` call (POSIX
# rmtree opens directories with `dir_fd`). Captured at import so fixture teardown never
# runs through a double a test installed on the shared `os` module.
_TEARDOWN_OS_FUNCTIONS = {
    name: getattr(os, name)
    for name in (
        "open",
        "close",
        "scandir",
        "stat",
        "lstat",
        "fstat",
        "rmdir",
        "unlink",
        "replace",
        "rename",
        "chmod",
    )
}


@contextlib.contextmanager
def _real_os_functions() -> Generator[None, None, None]:
    """Run teardown with the real `os` functions, then restore whatever the test set."""

    active = {name: getattr(os, name) for name in _TEARDOWN_OS_FUNCTIONS}
    for name, function in _TEARDOWN_OS_FUNCTIONS.items():
        setattr(os, name, function)
    try:
        yield
    finally:
        for name, function in active.items():
            setattr(os, name, function)


@contextlib.contextmanager
def _project_tmp_scope(project_root: Path, node_id: str) -> Generator[Path, None, None]:
    """Own one per-test scratch directory and remove it when the scope ends."""

    node_digest = hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:12]
    owned = OwnedFixtureDirectory.create(
        project_root,
        f"{node_digest}-{uuid4().hex[:8]}",
        fixture_root=fixture_root_for(project_root),
    )
    try:
        yield owned.directory
    finally:
        with _real_os_functions():
            _cleanup_owned_tmp(owned)


def _cleanup_owned_tmp(owned: OwnedFixtureDirectory) -> None:
    """Remove one owned fixture directory with strict ownership checks."""

    owned.cleanup()
    if not owned.directory.exists():
        return
    # Strict teardown: OwnedFixtureDirectory reports failures as warnings, so a leaked
    # handle would otherwise pass silently. Retry once only while the tree and its
    # ancestors keep their recorded identity, so the OS refusal (WinError 32 for an open
    # handle) fails the test; a replaced tree is never removed here.
    owned_now = os.path.samestat(
        owned.identity, os.stat(owned.directory, follow_symlinks=False)
    ) and all(
        os.path.samestat(expected, os.stat(path, follow_symlinks=False))
        for path, expected in owned.ancestors
    )
    if not owned_now:
        raise RuntimeError(f"Fixture directory lost its recorded ownership: {owned.directory}")
    _remove_project_tmp(owned.directory)


@pytest.fixture
def project_tmp(project_root: Path, request: pytest.FixtureRequest) -> Generator[Path, None, None]:
    """Create a per-test directory below the ignored project-local temporary root."""

    with _project_tmp_scope(project_root, request.node.nodeid) as path:
        yield path


@pytest.fixture(autouse=True)
def configured_fixture_root(tmp_path_factory: pytest.TempPathFactory):
    """Every shared fixture allocation uses this run's explicitly configured pytest basetemp.

    The basetemp must lie inside the repository root (the root ``pytest_sessionstart`` checks).
    The overridable ``project_root`` fixture is deliberately not used: a test may point it at a
    copy inside basetemp, which is a subtree of the fixture root, never an ancestor of it.
    ``fixture_root_for`` already narrows allocation to such an override.
    """
    with fixture_root_scope(REPOSITORY_ROOT, fixture_root=tmp_path_factory.getbasetemp()):
        yield
