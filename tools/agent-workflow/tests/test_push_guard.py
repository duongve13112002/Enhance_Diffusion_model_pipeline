"""push_guard in tool_guard.py and prepush_mark.py (decision 503): `git push` needs the marker of the pushed HEAD.

Every repository and marker lives under pytest's tmp_path; the project's own marker directory is never touched.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import guard_config as gc
import pytest
import tool_guard as tg
from conftest import git

CFG = gc.load()
MARKER_DIR = ".tmp/pm-state/prepush-ok"
SCRIPT = Path(__file__).resolve().parents[1] / "prepush_mark.py"
spec = importlib.util.spec_from_file_location("prepush_mark", SCRIPT)
assert spec is not None and spec.loader is not None
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)


@pytest.fixture
def proj(tmp_path: Path) -> Path:
    """A project root that is also a git repository with one commit."""
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    git(root, "add", "a.txt")
    git(root, "commit", "-q", "-m", "one")
    return root


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD").strip()


def mark(root: Path, sha: str) -> None:
    marker = root / MARKER_DIR / sha
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok\n", encoding="utf-8")


def verdict(
    root: Path,
    command: str,
    tool: str = "Bash",
    cwd: Path | None = None,
    mode: str = "pm",
    cfg: dict[str, Any] = CFG,
) -> tuple[str, list[str]]:
    args = argparse.Namespace(config=None, git_mode=mode, worktree=None)
    event = {
        "tool_name": tool,
        "tool_input": {"command": command},
        "session_id": "t-push",
        "cwd": str(cwd or root),
    }
    blocks, warns = tg.evaluate(tg.Context(event, cfg, args, root))
    return ("B" if blocks else "W" if warns else "A"), blocks + warns


BLOCKED = [
    "git push",
    "git push origin main",
    "git push -u origin main",
    "git -c core.quotepath=false push",
    "git status && git push",
    "git status; git push origin main",
    "(git push)",
    "git --no-pager push",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_push_without_marker_is_blocked_and_names_sha_and_lint(proj: Path, command: str) -> None:
    got, messages = verdict(proj, command)
    assert got == "B", messages
    text = "\n".join(messages)
    assert head(proj) in text
    assert CFG["push_guard"]["lint_command"] in text


@pytest.mark.parametrize("command", BLOCKED)
def test_push_with_marker_passes(proj: Path, command: str) -> None:
    mark(proj, head(proj))
    assert verdict(proj, command)[0] == "A"


def test_marker_is_per_head(proj: Path) -> None:
    mark(proj, head(proj))
    (proj / "a.txt").write_text("b\n", encoding="utf-8")
    git(proj, "commit", "-q", "-am", "two")
    assert verdict(proj, "git push")[0] == "B"
    mark(proj, head(proj))
    assert verdict(proj, "git push")[0] == "A"


def test_marker_for_a_prefix_or_other_name_does_not_count(proj: Path) -> None:
    sha = head(proj)
    mark(proj, sha[:12])
    mark(proj, "latest")
    assert verdict(proj, "git push")[0] == "B"


def test_powershell_spellings(proj: Path) -> None:
    for command in ("git push", "& git push origin main", "git.exe push", "& 'git' push"):
        assert verdict(proj, command, tool="PowerShell")[0] == "B", command
    mark(proj, head(proj))
    assert verdict(proj, "& git.exe push origin main", tool="PowerShell")[0] == "A"


def test_c_dir_selects_the_pushing_repository(proj: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    (other / "o.txt").write_text("o\n", encoding="utf-8")
    git(other, "add", "o.txt")
    git(other, "commit", "-q", "-m", "o")
    mark(proj, head(proj))  # the project's HEAD is marked, the other repository's is not
    here = tmp_path
    assert verdict(proj, f"git -C {other.as_posix()} push", cwd=here)[0] == "B"
    assert verdict(proj, f"git -C {proj.as_posix()} push", cwd=other)[0] == "A"
    assert verdict(proj, "git -C ../proj push", cwd=other)[0] == "A"
    assert verdict(proj, "git -C ../other push", cwd=proj)[0] == "B"
    assert verdict(proj, "git -C .. -C proj push", cwd=other)[0] == "A"
    assert (
        verdict(proj, f"cd {other.as_posix()} && git push", cwd=proj)[0] == "A"
    )  # a `cd` adds candidates


def test_cd_to_unmarked_repo_alone_is_blocked(proj: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    (other / "o.txt").write_text("o\n", encoding="utf-8")
    git(other, "add", "o.txt")
    git(other, "commit", "-q", "-m", "o")
    assert verdict(proj, f"git -C {other.as_posix()} push", cwd=other)[0] == "B"


def test_dry_run_passes(proj: Path) -> None:
    for command in ("git push --dry-run", "git push -n origin main", "git push --dry origin"):
        assert verdict(proj, command)[0] == "A", command


def test_commit_and_push_in_one_command_is_blocked_even_with_the_old_marker(proj: Path) -> None:
    mark(proj, head(proj))
    got, messages = verdict(proj, 'git commit -m "x" && git push')
    assert got == "B"
    assert "moves HEAD" in "\n".join(messages)
    assert (
        verdict(proj, "git push && git commit -m x")[0] == "A"
    )  # the push runs at the marked HEAD


def test_undeterminable_repository_fails_open(
    proj: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "GIT_CEILING_DIRECTORIES", str(tmp_path)
    )  # tmp_path may sit inside a work tree
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    assert verdict(proj, "git push", cwd=not_a_repo)[0] == "A"
    assert verdict(proj, "git -C $DIR push")[0] == "A"
    assert verdict(proj, "cd $DIR && git push")[0] == "A"
    assert verdict(proj, "git --git-dir=x push")[0] == "A"


def test_force_push_stays_blocked_by_the_git_guard_with_a_marker(proj: Path) -> None:
    mark(proj, head(proj))
    assert verdict(proj, "git push --force")[0] == "B"


def test_other_commands_and_modes_are_untouched(proj: Path) -> None:
    assert verdict(proj, "git status")[0] == "A"
    assert verdict(proj, "echo push")[0] == "A"
    assert verdict(proj, "git log --grep=push")[0] == "A"
    # A worker never pushes: its own rule blocks it, this check stays out of the way.
    assert verdict(proj, "git push", mode="worker")[0] == "B"
    assert not tg.check_push(
        tg.Context(
            {"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": str(proj)},
            CFG,
            argparse.Namespace(config=None, git_mode="worker", worktree=None),
            proj,
        )
    )


def test_mode_off_and_warn_overrides(proj: Path) -> None:
    for mode, expect in (("off", "A"), ("warn", "W")):
        cfg = copy.deepcopy(CFG)
        cfg["push_guard"]["mode"] = mode
        assert verdict(proj, "git push", cfg=cfg)[0] == expect, mode


def test_override_marker_dir_and_lint_command(proj: Path) -> None:
    cfg = copy.deepcopy(CFG)
    cfg["push_guard"]["marker_dir"] = "custom/ok"
    cfg["push_guard"]["lint_command"] = "run-my-lint"
    got, messages = verdict(proj, "git push", cfg=cfg)
    assert got == "B"
    assert "run-my-lint" in "\n".join(messages)
    marker = proj / "custom" / "ok" / head(proj)
    marker.parent.mkdir(parents=True)
    marker.write_text("ok", encoding="utf-8")
    assert verdict(proj, "git push", cfg=cfg)[0] == "A"


def test_a_crash_in_the_check_fails_open_and_is_logged(
    proj: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_ctx: Any) -> list[str]:
        raise RuntimeError("boom")

    monkeypatch.setattr(tg, "_push_reasons", boom)
    monkeypatch.setattr(tg, "CRASH_LOG", tmp_path / "crash.log")
    assert verdict(proj, "git push")[0] == "A"
    assert "push_guard" in (tmp_path / "crash.log").read_text(encoding="utf-8")


def test_git_failure_fails_open(proj: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a: Any, **_k: Any) -> Any:
        raise OSError("no git")

    monkeypatch.setattr(subprocess, "run", broken)
    assert verdict(proj, "git push")[0] == "A"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("mode", "maybe"),
        ("marker_dir", "../outside"),
        ("marker_dir", "C:/abs"),
        ("marker_dir", ""),
        ("lint_command", ""),
        ("lint_command", 3),
    ],
)
def test_invalid_push_guard_config_is_refused(field: str, value: Any) -> None:
    data = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    data["push_guard"][field] = value
    with pytest.raises(gc.ConfigError):
        gc.validate(data)


def test_missing_or_unknown_push_guard_field_is_refused() -> None:
    data = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    del data["push_guard"]["marker_dir"]
    with pytest.raises(gc.ConfigError, match="marker_dir"):
        gc.validate(data)
    data = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    del data["push_guard"]
    with pytest.raises(gc.ConfigError, match="push_guard"):
        gc.validate(data)


def test_hook_process_blocks_push_with_exit_2(proj: Path) -> None:
    """End to end through the real hook entry: exit code 2 and the reason on stderr."""
    event = {
        "tool_name": "Bash",
        "tool_input": {"command": "git push"},
        "cwd": str(proj),
        "session_id": "s",
    }
    proc = subprocess.run(
        [sys.executable, "-B", "-I", str(Path(tg.__file__)), "--git-mode", "pm"],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # The hook's root is the real project root, whose marker for this fixture's HEAD cannot exist.
    assert proc.returncode == 2, proc.stderr
    assert "pre-push marker" in proc.stderr


# prepush_mark.py


def test_prepush_mark_writes_the_marker_for_head(proj: Path) -> None:
    assert pm.main([str(proj)], root=proj) == 0
    marker = proj / MARKER_DIR / head(proj)
    assert marker.is_file()
    assert verdict(proj, "git push")[0] == "A"


def test_prepush_mark_marks_the_given_repository_not_the_root(proj: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    (other / "o.txt").write_text("o\n", encoding="utf-8")
    git(other, "add", "o.txt")
    git(other, "commit", "-q", "-m", "o")
    assert pm.main([str(other)], root=proj) == 0
    assert (proj / MARKER_DIR / head(other)).is_file()
    assert not (proj / MARKER_DIR / head(proj)).exists()


def test_prepush_mark_refuses_a_directory_without_head(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")  # no commit: no HEAD
    assert pm.main([str(empty)], root=tmp_path) == 1
    assert "no readable HEAD" in capsys.readouterr().err
    assert not (tmp_path / ".tmp").exists()


def test_prepush_mark_script_runs_standalone_in_a_copied_tree(proj: Path, tmp_path: Path) -> None:
    """The script's root is derived from its location: run a copy inside a fake project so nothing real is marked."""
    tree = tmp_path / "tree"
    tools = tree / "tools" / "agent-workflow"
    (tools / "hooks").mkdir(parents=True)
    shutil.copy(SCRIPT, tools / "prepush_mark.py")
    shutil.copy(Path(gc.__file__), tools / "hooks" / "guard_config.py")
    shutil.copy(gc.DEFAULT_PATH, tools / "guard_config.json")
    proc = subprocess.run(
        [sys.executable, "-B", "-I", str(tools / "prepush_mark.py"), str(proj)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (tree / MARKER_DIR / head(proj)).is_file()
