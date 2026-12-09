"""delete_scratch.py: junction-safe scratch delete (task cliint fix round 4). CPU only, tmp trees."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delete_scratch as ds


def make_link(link: Path, target: Path) -> None:
    """A directory link the current user can create: a junction on Windows, a symlink elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))  # type: ignore[attr-defined,unused-ignore]
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Path]:
    project = tmp_path / "proj"
    worktree = project / ".tmp" / "worktrees" / "wt"
    scratch = worktree / ".tmp" / "task" / "fix"
    (scratch / "sub").mkdir(parents=True)
    (scratch / "a.txt").write_bytes(b"12345")
    (scratch / "sub" / "b.bin").write_bytes(b"x" * 1000)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    (worktree / "src").mkdir()
    return {"project": project, "worktree": worktree, "scratch": scratch, "outside": outside}


def test_deletes_scratch_reports_bytes_and_never_follows_links(world: dict[str, Path]) -> None:
    make_link(world["scratch"] / "link", world["outside"])
    out = ds.delete_target(world["scratch"], world["project"], cwd=world["worktree"])
    assert out.refused is None and out.gone and out.freed == 1005 and out.denied == []
    assert (world["outside"] / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert "freed 1005 bytes" in out.line()


@pytest.mark.parametrize(
    "rel,reason",
    [
        ("proj/.tmp/other", "not below"),
        ("proj/.tmp/worktrees/wt", "--worktree"),
        ("proj/.tmp/worktrees/wt/.tmp", "only <worktree>"),
        ("proj/.tmp/worktrees/wt/src", "only <worktree>"),
        ("proj/.tmp/worktrees/wt/.tmp/task/../../src", "not below|only"),
        ("proj/.tmp/worktrees/wt/.tmp/missing", "not an existing folder"),
        ("proj/.tmp/worktrees", "not below"),
    ],
)
def test_refuses_everything_but_worktree_scratch(
    world: dict[str, Path], tmp_path: Path, rel: str, reason: str
) -> None:
    out = ds.delete_target(tmp_path / rel, world["project"], cwd=world["worktree"])
    assert out.refused is not None and re.search(reason, out.refused), out.refused
    assert world["scratch"].is_dir() and (world["worktree"] / "src").is_dir()


def test_refuses_relative_paths_links_in_the_chain_and_the_current_directory(
    world: dict[str, Path], tmp_path: Path
) -> None:
    project = world["project"]
    assert (
        ds.delete_target(Path("proj/x"), project, cwd=tmp_path).refused == "give an absolute path"
    )
    linked = world["worktree"] / ".tmp" / "linked"
    make_link(linked, world["outside"])
    assert "symlink or junction" in str(
        ds.delete_target(linked / "x", project, cwd=tmp_path).refused
    )
    assert "symlink or junction" in str(ds.delete_target(linked, project, cwd=tmp_path).refused)
    inside = world["scratch"] / "sub"
    assert "current directory" in str(
        ds.delete_target(world["scratch"], project, cwd=inside).refused
    )
    assert (world["outside"] / "keep.txt").exists() and world["scratch"].is_dir()


def test_whole_worktree_needs_the_flag_and_not_from_inside(
    world: dict[str, Path], tmp_path: Path
) -> None:
    wt = world["worktree"]
    assert "current directory" in str(
        ds.delete_target(wt, world["project"], cwd=wt / "src", worktree=True).refused
    )
    out = ds.delete_target(wt, world["project"], cwd=tmp_path, worktree=True)
    assert out.refused is None and out.gone


def test_main_exit_code_and_project_layout(
    world: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        ds.main([str(world["worktree"] / "nope")]) == 1
    )  # refused against the real project: exit 1
    assert "REFUSED" in capsys.readouterr().out
    here = Path(ds.__file__).resolve().parents[2]
    expected = here.parents[2] if here.parent.name == "worktrees" else here
    assert expected == ds.PROJECT


# --- fix round 5: a folder held as another process's current directory -------------------------------------------


def test_an_empty_folder_left_behind_is_named_with_its_reason(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The verifier saw an empty folder stay when the calling shell sat inside it: the line must say so."""
    real_rmdir = os.rmdir
    target = world["scratch"]

    def held(path: str) -> None:
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(str(target)):
            raise PermissionError(13, "The process cannot access the file")
        real_rmdir(path)

    monkeypatch.setattr(os, "rmdir", held)  # the module object delete_scratch uses
    out = ds.delete_target(target, world["project"], cwd=world["worktree"])
    assert out.refused is None and not out.gone and out.freed == 1005 and out.denied == []
    assert target.is_dir() and not any(target.iterdir())
    assert "LEFT: the folder is empty but could not be removed" in out.line()
    assert "current directory" in out.line() and "run again" in out.line()


def test_the_cwd_check_also_compares_real_paths(world: dict[str, Path]) -> None:
    """A cwd spelled through a link to the target is still inside it."""
    alias = world["worktree"] / ".tmp" / "alias"
    make_link(alias, world["scratch"])
    reason = ds.check_target(world["scratch"], world["project"], alias / "sub", worktree=False)
    assert reason == "the current directory is inside it"
    assert world["scratch"].is_dir()
