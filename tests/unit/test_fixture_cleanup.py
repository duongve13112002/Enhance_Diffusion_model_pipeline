"""Labelled F1-F4 regressions for test-owned fixture cleanup (no live inference)."""

from __future__ import annotations

import contextlib
import os
import stat
import subprocess
import sys
import warnings
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_visual_composition import _editor_inputs

import tests.conftest as fixtures
import tests.fixture_cleanup as cleanup
import tests.registry_authority_fixtures as registry_fixtures
from tests.fixture_cleanup import OwnedFixtureDirectory, _safe_cleanup_fixture_dir
from tests.registry_authority_fixtures import review_registry


def _link(link: Path, target: Path, kind: str) -> None:
    if kind == "junction":
        if os.name != "nt":
            pytest.skip("Windows junction regression")
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                pytest.skip("Symlink creation privilege unavailable")
            raise


def _unlink_link(link: Path) -> None:
    if link.is_junction():
        link.rmdir()
    else:
        link.unlink(missing_ok=True)


def _owned(root: Path, name: str = "owned") -> OwnedFixtureDirectory:
    return OwnedFixtureDirectory.create(root, name, fixture_root=root / ".tmp/tests")


def test_project_tmp_pass_and_readonly_tree(project_root, request):
    """F2: ordinary nested read-only files/directories are removed after pass."""
    with contextlib.closing(fixtures.project_tmp.__wrapped__(project_root, request)) as gen:
        directory = next(gen)
        child = directory / "child"
        child.mkdir()
        payload = child / "payload"
        payload.write_text("test-only", encoding="utf-8")
        payload.chmod(stat.S_IRUSR)
        child.chmod(stat.S_IRUSR)
        try:
            with pytest.raises(StopIteration):
                next(gen)
            assert not directory.exists()
        finally:
            if child.exists():
                child.chmod(stat.S_IRWXU)
            if payload.exists():
                payload.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_project_tmp_failure(project_root, request):
    with contextlib.closing(fixtures.project_tmp.__wrapped__(project_root, request)) as gen:
        directory = next(gen)
        (directory / "payload").write_text("test-only", encoding="utf-8")
        with pytest.raises(RuntimeError, match="test failure"):
            gen.throw(RuntimeError("test failure"))
        assert not directory.exists()


@pytest.mark.parametrize("finish", ["pass", "failure", "outer_setup_error"])
def test_registry_tracker_lifecycle(project_root, finish):
    """F3/F4: registered allocations clean on every active tracker exit."""
    with contextlib.closing(fixtures._test_teardown_tracker.__wrapped__()) as tracker:
        next(tracker)
        _, request, _, _, plan = _editor_inputs()
        registry, _ = review_registry(project_root, plan, source_bytes=request.source.data)
        directory = registry._store.database_path.parent
        assert directory.exists()
        if finish == "pass":
            with pytest.raises(StopIteration):
                next(tracker)
        else:
            with pytest.raises(RuntimeError, match=finish):
                tracker.throw(RuntimeError(finish))
        assert not directory.exists()


def test_registry_close_context_and_tuple_compatibility(project_root):
    _, request, _, _, plan = _editor_inputs()
    result = review_registry(project_root, plan, source_bytes=request.source.data)
    try:
        with result as (registry, authority):
            assert result[0] is registry and result[1] is authority
            directory = result.directory
            assert directory.exists()
        result.close()
        assert not directory.exists()
    finally:
        result.close()


@pytest.mark.parametrize("stage", ["store", "create_job", "add_artifact", "resolve_review_bundle"])
def test_f3_registry_internal_setup_error_is_owned_before_setup(project_tmp, monkeypatch, stage):
    """Every reproduced setup probe: both immediate and tracker cleanup apply."""
    _, request, _, _, plan = _editor_inputs()
    allocated = []
    create = OwnedFixtureDirectory.create

    def allocate(root, name, *, fixture_root):
        owned = create(root, name, fixture_root=fixture_root)
        allocated.append(owned.directory)
        return owned

    def fail(*args, **kwargs):
        assert allocated[0].exists()
        assert any(fixtures._CURRENT_TEST_CLEANUPS)
        raise RuntimeError(f"injected {stage}")

    monkeypatch.setattr(OwnedFixtureDirectory, "create", allocate)
    if stage == "store":
        monkeypatch.setattr(registry_fixtures, "CorrectionJobStore", fail)
    elif stage == "resolve_review_bundle":
        monkeypatch.setattr(registry_fixtures.ReviewedExecutionRegistry, stage, fail)
    else:
        monkeypatch.setattr(registry_fixtures.CorrectionJobStore, stage, fail)
    with contextlib.closing(fixtures._test_teardown_tracker.__wrapped__()) as tracker:
        next(tracker)
        with pytest.raises(RuntimeError, match=f"injected {stage}"):
            review_registry(project_tmp, plan, source_bytes=request.source.data)
        assert len(allocated) == 1 and not allocated[0].exists()
        with pytest.raises(StopIteration):
            next(tracker)
        assert not allocated[0].exists()


def test_f4_equal_empty_trackers_remove_only_their_own_identity():
    """F4 probe: an inner empty tracker must not remove the equal outer list."""
    initial = tuple(fixtures._CURRENT_TEST_CLEANUPS)
    called = []
    with (
        contextlib.closing(fixtures._test_teardown_tracker.__wrapped__()) as outer,
        contextlib.closing(fixtures._test_teardown_tracker.__wrapped__()) as inner,
    ):
        next(outer)
        outer_list = fixtures._CURRENT_TEST_CLEANUPS[-1]
        next(inner)
        with pytest.raises(StopIteration):
            next(inner)
        assert fixtures._CURRENT_TEST_CLEANUPS[-1] is outer_list
        assert fixtures.register_test_cleanup(lambda: called.append("outer"))
        with pytest.raises(StopIteration):
            next(outer)
    assert called == ["outer"]
    assert len(initial) == len(fixtures._CURRENT_TEST_CLEANUPS)
    assert all(a is b for a, b in zip(initial, fixtures._CURRENT_TEST_CLEANUPS, strict=True))


@pytest.mark.parametrize("kind", ["junction", "directory_symlink", "file_symlink"])
def test_f1_f2_descendant_links_never_delete_or_chmod_the_target(project_tmp, kind):
    """F1/F2 siblings: native junction and symlinks, including read-only target."""
    owned = _owned(project_tmp)
    outside = project_tmp / "outside"
    outside.mkdir()
    payload = outside / "payload"
    payload.write_text("survivor", encoding="utf-8")
    payload.chmod(stat.S_IRUSR)
    mode = payload.stat().st_mode
    try:
        _link(owned.directory / "link", payload if kind == "file_symlink" else outside, kind)
        owned.cleanup()
        assert not owned.directory.exists()
        assert payload.read_text(encoding="utf-8") == "survivor"
        assert payload.stat().st_mode == mode
    finally:
        payload.chmod(stat.S_IRUSR | stat.S_IWUSR)
        owned.cleanup()


@pytest.mark.parametrize("ancestor", ["root", ".tmp", "tests"])
@pytest.mark.parametrize("kind", ["junction", "directory_symlink"])
def test_f1_redirected_ancestors_are_refused(project_tmp, ancestor, kind):
    """F1 redirected-base probe and its .tmp/project-root siblings."""
    root = project_tmp / "synthetic"
    root.mkdir()
    owned = _owned(root)
    redirect = {"root": root, ".tmp": root / ".tmp", "tests": root / ".tmp/tests"}[ancestor]
    saved = project_tmp / "saved"
    redirect.rename(saved)
    try:
        _link(redirect, saved, kind)
        with pytest.warns(UserWarning, match="Refusing redirected"):
            owned.cleanup()
        victim = saved / owned.directory.relative_to(redirect)
        assert victim.exists()
    finally:
        if redirect.is_symlink() or redirect.is_junction():
            _unlink_link(redirect)
        saved.rename(redirect)
        owned.cleanup()


@pytest.mark.parametrize("kind", ["directory", "junction", "directory_symlink"])
def test_f1_replaced_owned_root_is_refused(project_tmp, kind):
    """F1 root-junction probe; regular replacement cannot inherit ownership either."""
    owned = _owned(project_tmp)
    original = owned.directory.with_name("original")
    owned.directory.rename(original)
    outside = project_tmp / "outside"
    outside.mkdir()
    (outside / "sentinel").write_text("survivor", encoding="utf-8")
    try:
        if kind == "directory":
            owned.directory.mkdir()
        else:
            _link(owned.directory, outside, kind)
        with pytest.warns(UserWarning, match="Refusing (replaced|redirected)"):
            owned.cleanup()
        assert (outside / "sentinel").read_text(encoding="utf-8") == "survivor"
        assert original.exists()
    finally:
        if owned.directory.is_symlink() or owned.directory.is_junction():
            _unlink_link(owned.directory)
        elif owned.directory.exists():
            owned.directory.rmdir()
        original.rename(owned.directory)
        owned.cleanup()


@pytest.mark.parametrize(
    "which", ["shared", "outside", "nested", "fallback", "missing_root", "missing_root_shared"]
)
def test_f1_no_pathname_or_shared_root_authority(project_tmp, which):
    """F1 omitted-root, component fallback and shared-root probes are refusals."""
    owned = _owned(project_tmp)
    base = project_tmp / ".tmp/tests"
    outside = project_tmp / ".tmp/unrelated/tests/victim"
    outside.mkdir(parents=True)
    nested = owned.directory / "nested"
    nested.mkdir()
    candidate = {
        "shared": base,
        "outside": outside,
        "nested": nested,
        "fallback": outside,
        "missing_root_shared": base,
    }.get(which, owned.directory)
    try:
        with pytest.warns(UserWarning, match="Refusing"):
            if which in {"shared", "outside", "nested"}:
                replace(owned, directory=candidate, identity=candidate.lstat()).cleanup()
            else:
                _safe_cleanup_fixture_dir(candidate, project_root=None)
        assert candidate.exists()
        with pytest.warns(UserWarning, match="without recorded ownership"):
            _safe_cleanup_fixture_dir(outside, project_root=project_tmp)
        assert outside.exists()
    finally:
        owned.cleanup()


@pytest.mark.parametrize("kind", ["directory", "junction", "directory_symlink"])
def test_f1_replacement_between_inspection_and_traversal(project_tmp, monkeypatch, kind):
    """F1 race probe: replace a classified directory immediately before opening it."""
    owned = _owned(project_tmp)
    child = owned.directory / "child"
    child.mkdir()
    outside = project_tmp / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_text("survivor", encoding="utf-8")
    saved = owned.directory / "saved"
    # Check privilege before injecting a side effect into cleanup.
    if kind != "directory":
        probe = project_tmp / "probe"
        _link(probe, outside, kind)
        _unlink_link(probe)
    pin_name = "_windows_pin" if os.name == "nt" else "_posix_open_directory"
    original_pin = getattr(cleanup, pin_name)
    attempted = False
    replaced = False

    @contextlib.contextmanager
    def swap(name, expected, **kwargs):
        nonlocal attempted, replaced
        if not attempted and (Path(name) == child or str(name) == child.name):
            attempted = True
            child.rename(saved)
            if kind == "directory":
                child.mkdir()
                (child / "sentinel").write_text("survivor", encoding="utf-8")
            else:
                _link(child, outside, kind)
            replaced = True
        with original_pin(name, expected, **kwargs) as value:
            yield value

    try:
        with monkeypatch.context() as patch:
            patch.setattr(cleanup, pin_name, swap)
            with pytest.warns(UserWarning, match="Fixture cleanup refused or failed") as seen:
                owned.cleanup()
        assert attempted
        if replaced:
            survivor = child / "sentinel" if kind == "directory" else sentinel
            assert survivor.read_text(encoding="utf-8") == "survivor"
        else:
            # Windows may refuse rename at the pinned parent before the swap.
            assert os.name == "nt" and child.exists() and not saved.exists()
            assert any("WinError 32" in str(warning.message) for warning in seen)
        assert sentinel.read_text(encoding="utf-8") == "survivor"
    finally:
        owned.cleanup()


def test_f1_pin_rechecks_identity_after_plain_replacement(project_tmp):
    """Identity guard also applies when replacement precedes ancestor pinning."""
    owned = _owned(project_tmp)
    child = owned.directory / "child"
    child.mkdir()
    expected = child.lstat()
    child.rename(owned.directory / "saved")
    child.mkdir()
    (child / "sentinel").write_text("survivor", encoding="utf-8")
    try:
        pin = cleanup._windows_pin if os.name == "nt" else cleanup._posix_open_directory
        with pytest.raises(ValueError, match="replaced"), pin(child, expected):
            pytest.fail("Replacement acquired old ownership")
        assert (child / "sentinel").read_text(encoding="utf-8") == "survivor"
    finally:
        owned.cleanup()


def test_f2_readonly_hardlink_never_changes_outside_mode(project_tmp):
    """F2 probe: unlink is allowed; repairing a shared inode's mode is forbidden."""
    owned = _owned(project_tmp)
    outside = project_tmp / "outside-file"
    outside.write_text("survivor", encoding="utf-8")
    os.link(outside, owned.directory / "alias")
    outside.chmod(stat.S_IRUSR)
    mode = outside.stat().st_mode
    try:
        if os.name == "nt":
            with pytest.warns(UserWarning, match="shared fixture inode"):
                owned.cleanup()
            assert owned.directory.exists()
        else:
            owned.cleanup()
            assert not owned.directory.exists()
        assert outside.stat().st_mode == mode
        assert outside.read_text(encoding="utf-8") == "survivor"
    finally:
        outside.chmod(stat.S_IRUSR | stat.S_IWUSR)
        owned.cleanup()


@pytest.mark.skipif(os.name != "nt", reason="Windows no-replacement handle adapter")
def test_f1_windows_pin_blocks_rename_and_releases_handle(project_tmp):
    owned = _owned(project_tmp)
    try:
        with (
            cleanup._windows_pin(owned.directory, owned.identity),
            pytest.raises(PermissionError),
        ):
            owned.directory.rename(owned.directory.with_name("replacement"))
        renamed = owned.directory.with_name("renamed")
        owned.directory.rename(renamed)
        renamed.rename(owned.directory)
    finally:
        owned.cleanup()


def test_f1_changed_plain_ancestor_identity_is_refused(project_tmp):
    owned = _owned(project_tmp)
    base = owned.directory.parent
    saved = base.with_name("saved-base")
    base.rename(saved)
    base.mkdir()
    try:
        with pytest.warns(UserWarning, match="replaced fixture ancestor"):
            owned.cleanup()
        assert (saved / owned.directory.name).exists()
    finally:
        base.rmdir()
        saved.rename(base)
        owned.cleanup()


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive pathname aliases")
def test_f1_windows_case_alias_keeps_recorded_ownership(project_tmp):
    owned = _owned(project_tmp)
    try:
        _safe_cleanup_fixture_dir(
            Path(str(owned.directory).upper()),
            project_root=Path(str(project_tmp).upper()),
            ownership=owned,
        )
        assert not owned.directory.exists()
    finally:
        owned.cleanup()


@settings(max_examples=30, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.sampled_from([".tmp", "tests", "..", "unrelated", "nested"]), max_size=4))
def test_f1_generated_pathnames_cannot_transfer_ownership(project_tmp, parts):
    """Generated allowlist invariant; the fixture root is reused but each owner is fresh."""
    owned = _owned(project_tmp)
    try:
        with warnings.catch_warnings(record=True):
            replace(owned, directory=project_tmp.joinpath(*parts)).cleanup()
        assert owned.directory.exists()
    finally:
        owned.cleanup()


@pytest.mark.parametrize("bad_root", ["relative", "dotdot"])
def test_f1_allocation_refuses_ambiguous_root(project_tmp, bad_root):
    root = Path("relative") if bad_root == "relative" else project_tmp / ".."
    with pytest.raises(ValueError, match=r"absolute.*no '\.\.'"):
        _owned(root)


def test_f1_scope_refuses_a_fixture_root_outside_the_project_root(project_tmp):
    """The scope entry point keeps the containment invariant the autouse fixture relies on."""
    root = project_tmp / "synthetic"
    root.mkdir()
    outside = project_tmp / "outside"
    outside.mkdir()
    with (
        pytest.raises(ValueError, match="Fixture root must remain inside the project root"),
        cleanup.fixture_root_scope(root, fixture_root=outside),
    ):
        pytest.fail("the scope must not be entered")
    assert not list(outside.iterdir())


def test_f1_a_project_root_override_inside_basetemp_gets_a_contained_scratch(
    tmp_path, tmp_path_factory
):
    """A copied project root is a subtree of basetemp; allocation narrows to it, never leaves it."""
    root = tmp_path / "project"
    root.mkdir()
    base = tmp_path_factory.getbasetemp()
    assert root.is_relative_to(base) and not base.is_relative_to(root)
    assert cleanup.fixture_root_for(root) == root
    with fixtures._project_tmp_scope(root, "override-node") as directory:
        assert directory.parent == root
        (directory / "payload").write_text("test-only", encoding="utf-8")
    assert not directory.exists()


@pytest.mark.parametrize("component", [".tmp", "tests"])
def test_f1_allocation_refuses_redirected_storage(project_tmp, component):
    root = project_tmp / "synthetic"
    root.mkdir()
    outside = project_tmp / "outside"
    outside.mkdir()
    link = root / ".tmp"
    if component == "tests":
        link.mkdir()
        link /= "tests"
    try:
        _link(link, outside, "junction" if os.name == "nt" else "directory_symlink")
        with pytest.raises(ValueError, match="redirected"):
            _owned(root)
        assert not list(outside.iterdir())
    finally:
        _unlink_link(link)


def _child_env(project_root, scratch):
    env = os.environ.copy()
    env.update(
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join((str(project_root / "src"), str(project_root / "tests/unit"))),
        TMP=str(scratch),
        TEMP=str(scratch),
        HYPOTHESIS_STORAGE_DIRECTORY=str(scratch / "hypothesis"),
    )
    return env


def test_real_pytest_pass_failure_and_setup_errors_are_finalized(project_root, project_tmp):
    """F3 lifecycle probe: deliberate failures belong to a bounded child pytest run."""
    (project_tmp / "synthetic").mkdir()
    module = project_tmp / "test_lifecycle.py"
    module.write_text(
        """import os
from pathlib import Path
import pytest
import image_correction
import tests.registry_authority_fixtures as registry_helpers
from test_visual_composition import _editor_inputs

assert Path(image_correction.__file__).resolve().is_relative_to(
    Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]).resolve())

@pytest.fixture
def project_root():
    root = Path(__file__).parent / 'synthetic'
    root.mkdir(exist_ok=True)
    return root

@pytest.fixture
def outer_error(project_tmp):
    raise RuntimeError('deliberate outer setup error')

@pytest.fixture
def registry_error(project_root, monkeypatch):
    _, request, _, _, plan = _editor_inputs()
    def fail(*args, **kwargs):
        raise RuntimeError('deliberate registry setup error')
    monkeypatch.setattr(registry_helpers, 'CorrectionJobStore', fail)
    registry_helpers.review_registry(project_root, plan, source_bytes=request.source.data)

def test_pass(project_tmp):
    (project_tmp / 'payload').write_text('test-only')

def test_failure(project_tmp):
    assert False, 'deliberate test failure'

def test_outer_setup(outer_error):
    pass

def test_registry_setup(registry_error):
    pass
""",
        encoding="utf-8",
    )
    command = [
        sys.executable,
        "-B",
        str(Path(sys.executable).parents[2] / "tools/agent-workflow/test_slot.py"),
        "--",
        sys.executable,
        "-B",
        "-X",
        "faulthandler",
        "-m",
        "pytest",
        "-p",
        "tests.conftest",
        str(module),
        "-n",
        "2",
        f"--basetemp={project_tmp / 'synthetic/child-base'}",
        "-o",
        f"pythonpath={(project_root / 'src').as_posix()}",
        "-o",
        f"cache_dir={project_tmp / 'child-cache'}",
        "-q",
    ]
    result = subprocess.run(
        command,
        cwd=project_root,
        env=_child_env(project_root, project_tmp),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed, 1 passed, 2 errors" in result.stdout, result.stdout + result.stderr
    assert not list((project_tmp / "synthetic/child-base").rglob("visual-registry-*"))
    assert not (project_tmp / "synthetic/.tmp/tests").exists()


def test_registry_atexit_fallback_without_active_tracker(project_root, project_tmp):
    """Review sibling probe: normal Python exit cleans a tuple-only helper caller."""
    script = """import os
from pathlib import Path
import image_correction
from tests.conftest import _CURRENT_TEST_CLEANUPS
from tests.registry_authority_fixtures import review_registry
from tests.fixture_cleanup import fixture_root_scope
assert not _CURRENT_TEST_CLEANUPS
assert Path(image_correction.__file__).resolve().is_relative_to(
    Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]).resolve())
with fixture_root_scope(Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]).parent,
                        fixture_root=Path(os.environ['TEMP'])):
    from test_visual_composition import _editor_inputs
    _, request, _, _, plan = _editor_inputs()
    result = review_registry(Path.cwd(), plan, source_bytes=request.source.data)
print(result.directory.name)
"""
    script_file = project_tmp / "registry_child.py"
    script_file.write_text(script, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", str(script_file)],
        cwd=project_tmp,
        env={
            **_child_env(project_root, project_tmp),
            "PYTHONPATH": os.pathsep.join(
                (str(project_root / "src"), str(project_root), str(project_root / "tests/unit"))
            ),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().startswith("visual-registry-")
    assert not list(project_tmp.glob("visual-registry-*"))
