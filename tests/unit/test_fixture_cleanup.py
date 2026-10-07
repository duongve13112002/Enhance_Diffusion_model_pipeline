"""Regression tests for automatic teardown cleanup of project_tmp and review_registry fixtures."""

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path
from uuid import uuid4

import pytest
from test_visual_composition import _editor_inputs

from tests.conftest import _safe_cleanup_fixture_dir, _test_teardown_tracker, project_tmp
from tests.registry_authority_fixtures import review_registry


def _create_directory_link(link_path: Path, target_path: Path) -> bool:
    """Create a directory junction on Windows or a directory symlink on other platforms.

    Return True if link was created, or False if the platform refuses.
    """
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target_path), str(link_path))
            return True
        except (AttributeError, OSError):
            pass
    try:
        link_path.symlink_to(target_path, target_is_directory=True)
        return True
    except (NotImplementedError, OSError):
        return False


def test_project_tmp_directory_is_removed_after_fixture_finishes_and_outside_target_survives(
    project_root: Path,
    request: pytest.FixtureRequest,
) -> None:
    """Test that project_tmp directory is deleted at teardown and linked outside targets survive."""
    gen = project_tmp.__wrapped__(project_root, request)
    fixture_dir = next(gen)

    assert fixture_dir.exists()
    assert fixture_dir.is_dir()

    # Create regular and read-only entries inside fixture_dir
    (fixture_dir / "regular.txt").write_text("regular data", encoding="utf-8")
    ro_file = fixture_dir / "readonly.txt"
    ro_file.write_text("read-only data", encoding="utf-8")
    ro_file.chmod(stat.S_IREAD)

    ro_dir = fixture_dir / "readonly_subdir"
    ro_dir.mkdir()
    (ro_dir / "nested.txt").write_text("nested data", encoding="utf-8")
    ro_dir.chmod(stat.S_IREAD)

    # Create a target directory outside fixture_dir
    outside_target = project_root / ".tmp" / "tests" / f"outside-target-{uuid4().hex[:8]}"
    outside_target.mkdir(parents=True, exist_ok=True)
    outside_file = outside_target / "survivor.txt"
    outside_file.write_text("survivor content", encoding="utf-8")

    link_path = fixture_dir / "link_to_outside"
    link_created = _create_directory_link(link_path, outside_target)

    try:
        # Finish the yield fixture (teardown phase)
        with pytest.raises(StopIteration):
            next(gen)

        # The fixture directory must be completely removed
        assert not fixture_dir.exists(), f"Fixture directory {fixture_dir} was not deleted"

        # The outside target and its contents must survive intact
        assert outside_target.exists(), "Outside target directory was unexpectedly deleted"
        assert outside_file.exists(), "File inside the outside target was unexpectedly deleted"
        assert outside_file.read_text(encoding="utf-8") == "survivor content"
    finally:
        _safe_cleanup_fixture_dir(outside_target, project_root=project_root)

    if not link_created:
        pytest.skip("Platform refused directory junction and symlink creation")


def test_project_tmp_cleans_up_after_failing_test(
    project_root: Path,
    request: pytest.FixtureRequest,
) -> None:
    """Test that project_tmp cleans up its directory even after a failing test."""
    gen = project_tmp.__wrapped__(project_root, request)
    fixture_dir = next(gen)

    assert fixture_dir.exists()
    (fixture_dir / "payload.txt").write_text("payload before failure", encoding="utf-8")

    # Simulate an exception occurring inside the test function
    with contextlib.suppress(RuntimeError):
        gen.throw(RuntimeError("simulated test failure"))

    assert not fixture_dir.exists(), f"{fixture_dir} was not deleted after test failure"


def test_visual_registry_cleans_up_directory_and_preserves_linked_target(
    project_root: Path,
) -> None:
    """review_registry deletes its directory on close; linked outside targets survive."""
    _, request, _, _, plan = _editor_inputs()
    result = review_registry(project_root, plan, source_bytes=request.source.data)
    reg, _ = result
    directory = reg._store.database_path.parent

    assert directory.exists()
    assert directory.is_dir()

    # Add read-only file inside visual registry directory
    ro_file = directory / "ro_note.txt"
    ro_file.write_text("ro note", encoding="utf-8")
    ro_file.chmod(stat.S_IREAD)

    # Create outside target directory
    outside_target = project_root / ".tmp" / "tests" / f"outside-vr-target-{uuid4().hex[:8]}"
    outside_target.mkdir(parents=True, exist_ok=True)
    outside_file = outside_target / "vr_survivor.txt"
    outside_file.write_text("vr survivor content", encoding="utf-8")

    link_path = directory / "link_outside"
    link_created = _create_directory_link(link_path, outside_target)

    try:
        # Explicit close/teardown
        result.close()

        assert not directory.exists(), f"Visual registry directory {directory} was not deleted"
        assert outside_target.exists(), "Outside target directory was unexpectedly deleted"
        assert outside_file.exists(), "Outside target file was unexpectedly deleted"
        assert outside_file.read_text(encoding="utf-8") == "vr survivor content"
    finally:
        _safe_cleanup_fixture_dir(outside_target, project_root=project_root)

    if not link_created:
        pytest.skip("Platform refused directory junction and symlink creation")


def test_visual_registry_cleans_up_at_teardown_when_driven_with_tracker(
    project_root: Path,
) -> None:
    """Test that review_registry directory is automatically deleted at test teardown."""
    tracker_gen = _test_teardown_tracker.__wrapped__()
    next(tracker_gen)

    _, request, _, _, plan = _editor_inputs()
    reg, _ = review_registry(project_root, plan, source_bytes=request.source.data)
    directory = reg._store.database_path.parent

    assert directory.exists()

    # Advance the teardown tracker generator to execute teardown cleanups
    with pytest.raises(StopIteration):
        next(tracker_gen)

    assert not directory.exists(), (
        f"Visual registry directory {directory} was not deleted at test teardown"
    )


def test_visual_registry_cleans_up_after_failure_when_driven_with_tracker(
    project_root: Path,
) -> None:
    """Test that review_registry directory is deleted at teardown even when the test fails."""
    tracker_gen = _test_teardown_tracker.__wrapped__()
    next(tracker_gen)

    _, request, _, _, plan = _editor_inputs()
    reg, _ = review_registry(project_root, plan, source_bytes=request.source.data)
    directory = reg._store.database_path.parent

    assert directory.exists()

    # Simulate an exception in the test during teardown
    with contextlib.suppress(RuntimeError):
        tracker_gen.throw(RuntimeError("simulated test failure during active registry"))

    assert not directory.exists(), (
        f"Visual registry directory {directory} was not deleted after test failure"
    )


def test_visual_registry_context_manager_cleans_up_on_exit(
    project_root: Path,
) -> None:
    """Test that review_registry used as a context manager cleans up its directory on exit."""
    _, request, _, _, plan = _editor_inputs()

    with review_registry(project_root, plan, source_bytes=request.source.data) as (reg, authority):
        directory = reg._store.database_path.parent
        assert directory.exists()
        assert authority is not None

    assert not directory.exists(), (
        f"Visual registry directory {directory} still exists after context exit"
    )


def test_cleanup_refuses_directories_outside_tests_tmp(project_root: Path) -> None:
    """Safety guard: verify that paths outside .tmp/tests are never deleted."""
    outside_dir = project_root / ".tmp" / f"outside-safe-guard-{uuid4().hex[:8]}"
    outside_dir.mkdir(parents=True, exist_ok=True)
    probe_file = outside_dir / "safe.txt"
    probe_file.write_text("must never be deleted", encoding="utf-8")

    try:
        with pytest.warns(UserWarning, match=r"Refusing to delete directory outside \.tmp/tests"):
            _safe_cleanup_fixture_dir(outside_dir, project_root=project_root)

        assert outside_dir.exists(), "Directory outside .tmp/tests was unexpectedly deleted"
        assert probe_file.exists(), "File outside .tmp/tests was unexpectedly deleted"
    finally:
        probe_file.unlink(missing_ok=True)
        outside_dir.rmdir()
