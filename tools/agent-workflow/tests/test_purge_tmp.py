"""Tests for purge_tmp.py (PM disk cleanup): containment, archive-before-delete, manifest and secrets protection."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "purge_tmp.py"


@pytest.fixture
def pt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("purge_tmp", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = (tmp_path / "proj").resolve()
    (project / ".tmp" / "worktrees").mkdir(parents=True)
    monkeypatch.setattr(module, "PROJECT", project)
    monkeypatch.setattr(module, "ARCHIVE", project / ".tmp" / "pm-archive")
    return module


def make_worktree(project: Path, name: str = "wt1") -> Path:
    wt = project / ".tmp" / "worktrees" / name
    (wt / ".tmp" / "pytest-1").mkdir(parents=True)
    (wt / ".tmp" / "report.md").write_text("report", encoding="utf-8")
    (wt / ".tmp" / "big.bin").write_bytes(b"x" * 10)
    (wt / ".tmp" / "pytest-1" / "log.txt").write_text("basetemp", encoding="utf-8")
    (wt / ".secrets").mkdir()
    (wt / ".secrets" / "key.txt").write_text("dummy", encoding="utf-8")
    return wt


def test_project_scripts_dir_is_two_levels_below_the_root_in_the_tracked_location() -> None:
    assert (
        SCRIPT.parents[2] == Path(__file__).resolve().parents[3]
    )  # tools/agent-workflow -> project root


def test_archive_remove_keeps_small_reports_and_deletes_the_tree(pt: ModuleType) -> None:
    wt = make_worktree(pt.PROJECT)
    pt.archive_remove([str(wt)])
    assert not wt.exists()
    archived = pt.ARCHIVE / "wt1"
    assert (archived / "report.md").read_text(encoding="utf-8") == "report"
    assert not (archived / "big.bin").exists()  # not a report suffix
    assert not (archived / "pytest-1").exists()  # basetemp trees are skipped
    assert not list(pt.ARCHIVE.rglob("key.txt"))  # .secrets is never archived


@pytest.mark.parametrize("relative", ["..", "../outside", "."])
def test_paths_outside_the_project_tmp_are_refused(pt: ModuleType, relative: str) -> None:
    for target in (pt.PROJECT / relative, pt.PROJECT, pt.PROJECT / "src"):
        with pytest.raises(SystemExit, match="refusing"):
            pt.archive_remove([str(target)])


def test_a_sibling_directory_outside_tmp_is_refused_even_inside_the_project(
    pt: ModuleType,
) -> None:
    (pt.PROJECT / "models").mkdir()
    (pt.PROJECT / "models" / "w.bin").write_bytes(b"1")
    with pytest.raises(SystemExit, match=r"outside \.tmp"):
        pt.purge_older(str(pt.PROJECT / "models"), 0)
    assert (pt.PROJECT / "models" / "w.bin").exists()


def test_purge_children_removes_matching_dirs_only_and_never_secrets(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    for name in ("pytest-a", "pytest-b", "keep-me", ".secrets"):
        (tmp / name).mkdir()
        (tmp / name / "f.txt").write_text("x", encoding="utf-8")
    pt.purge_children(str(tmp), ["pytest-*", ".secrets"])
    assert not (tmp / "pytest-a").exists() and not (tmp / "pytest-b").exists()
    assert (tmp / "keep-me" / "f.txt").exists() and (tmp / ".secrets" / "f.txt").exists()


def test_a_tree_holding_a_manifest_bound_file_is_kept(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    (tmp / "review").mkdir()
    (tmp / "pytest-evidence").mkdir()
    (tmp / "pytest-evidence" / "bound.json").write_text("{}", encoding="utf-8")
    (tmp / "pytest-other").mkdir()
    (tmp / "review" / "candidate-manifest.json").write_text(
        json.dumps({"files": [{"path": ".tmp/pytest-evidence/bound.json"}]}), encoding="utf-8"
    )
    pt.purge_children(str(tmp), ["pytest-*"])
    assert (tmp / "pytest-evidence" / "bound.json").exists() and not (tmp / "pytest-other").exists()


def test_purge_older_deletes_by_age_and_skips_secrets_and_bound_files(pt: ModuleType) -> None:
    parent = pt.PROJECT / ".tmp" / "scratch"
    parent.mkdir()
    old, recent = parent / "old-dir", parent / "recent-dir"
    for d in (old, recent, parent / ".secrets"):
        d.mkdir()
        (d / "f").write_text("x", encoding="utf-8")
    (parent / "old.txt").write_text("x", encoding="utf-8")
    past = time.time() - 48 * 3600
    for p in (old, parent / "old.txt", parent / ".secrets"):
        os.utime(p, (past, past))
    pt.purge_older(str(parent), 24)
    assert not old.exists() and not (parent / "old.txt").exists()
    assert recent.exists() and (parent / ".secrets" / "f").exists()


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions")
def test_a_junction_inside_a_purged_tree_is_not_followed(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    target = tmp / "precious"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    victim = tmp / "pytest-victim"
    victim.mkdir()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(victim / "link"), str(target)],
        check=True,
        capture_output=True,
    )
    pt.purge_children(str(tmp), ["pytest-*"])
    assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    "argv", [[], ["nonsense"], ["archive-remove"], ["purge-children", "d"], ["purge-older", "d"]]
)
def test_bad_command_lines_exit_with_usage_not_a_traceback(pt: ModuleType, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as info:
        pt.main(argv)
    assert "purge_tmp.py" in str(info.value) or "unknown" in str(info.value)


def test_purge_older_rejects_a_non_numeric_age(pt: ModuleType) -> None:
    with pytest.raises(SystemExit, match="hours must be a number"):
        pt.main(["purge-older", str(pt.PROJECT / ".tmp"), "soon"])
