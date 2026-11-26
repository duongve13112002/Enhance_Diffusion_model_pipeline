"""WinError 206 class: an agy launch fits CreateProcess limits or is refused (R-261)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_agy_round2 import record
from test_cli_worker_agy import agy, agy_world

__all__ = ["agy_world"]

LIMIT = agy.CMDLINE_LIMIT


def many_siblings(w, count: int = 40) -> None:
    for index in range(count):
        (w.root / ".tmp/worktrees" / f"sibling-{index:02d}").mkdir()


def controller(started: list[list[str]]):
    def start(cmd, *args, **kwargs):
        started.append(cmd)
        raise RuntimeError("reached spawn")

    return SimpleNamespace(
        start=start,
        finish=lambda *a: False,
        python=Path("python.exe"),
        wrapper=Path("agy_spawn.py"),
        wrapped=lambda cmd: ["python.exe", "-B", "-I", "-S", "agy_spawn.py", "--", *cmd],
    )


def launch(w, monkeypatch, cmd, env=None):
    cw = agy.module("cli_worker")
    started: list[list[str]] = []
    monkeypatch.setattr(cw, "update_entry", lambda *a, **k: True)
    monkeypatch.setattr(agy.module("owned_process_tree"), "factory", lambda *a: controller(started))
    with pytest.raises((ValueError, RuntimeError)) as caught:
        cw.launch_agy_process(
            "unit",
            w.worker,
            cmd,
            env or {},
            w.root / ".tmp/unit.log",
            1,
            w.root / ".tmp/unit.err",
        )
    return caught.value, started


def test_forty_siblings_overflow_inline_json_but_the_settings_file_fits(agy_world, monkeypatch):
    w = agy_world
    many_siblings(w)
    inline = agy.build_command(w.worker, w.root / "brief.md", False)
    # The measured failure: the inline deny list alone is longer than a whole command line may be.
    assert len(inline[inline.index("--settings") + 1]) > LIMIT
    policy = agy.module("agy_hooks").prepare(w.worker)
    settings_file = agy.module("agy_hooks").settings_path(policy)
    cmd = agy.build_command(w.worker, w.root / "brief.md", False, settings_file)
    assert cmd[cmd.index("--settings") + 1] == str(settings_file)
    assert len(subprocess.list2cmdline(cmd)) < 3000
    # The file carries the unchanged JSON.
    assert settings_file.read_text("utf8") == inline[inline.index("--settings") + 1]
    record(w)
    error, started = launch(w, monkeypatch, cmd)
    assert str(error) == "reached spawn" and started == [cmd]  # preflight passed, spawn reached


def test_oversize_inline_settings_is_refused_before_spawn(agy_world, monkeypatch):
    w = agy_world
    many_siblings(w)
    record(w)
    cmd = agy.build_command(w.worker, w.root / "brief.md", False)
    error, started = launch(w, monkeypatch, cmd)
    assert str(error).startswith("AGY_LAUNCH_LIMIT:inner_argv:") and "after --settings" in str(
        error
    )
    assert started == []


def test_tampered_settings_file_is_refused_before_spawn(agy_world, monkeypatch):
    w = agy_world
    policy = agy.module("agy_hooks").prepare(w.worker)
    settings_file = agy.module("agy_hooks").settings_path(policy)
    cmd = agy.build_command(w.worker, w.root / "brief.md", False, settings_file)
    record(w)
    original = settings_file.read_text("utf8")
    settings_file.write_text(original.replace('"deny"', '"deny_"', 1), encoding="utf8")
    error, started = launch(w, monkeypatch, cmd)
    assert "changed after the host wrote it" in str(error) and started == []
    settings_file.unlink()
    error, started = launch(w, monkeypatch, cmd)
    assert "missing or linked" in str(error) and started == []


def test_a_worktree_created_between_prepare_and_launch_is_not_a_tamper(agy_world, monkeypatch):
    w = agy_world
    policy = agy.module("agy_hooks").prepare(w.worker)
    settings_file = agy.module("agy_hooks").settings_path(policy)
    cmd = agy.build_command(w.worker, w.root / "brief.md", False, settings_file)
    record(w)
    (w.root / ".tmp/worktrees/created-after-prepare").mkdir()  # the live deny list now differs
    assert agy.module("agy_hooks").settings_text(w.ax) != settings_file.read_text("utf8")
    error, started = launch(w, monkeypatch, cmd)
    assert str(error) == "reached spawn" and started == [cmd]


def test_settings_file_outside_the_policy_directory_is_refused(agy_world, monkeypatch):
    w = agy_world
    hooks = agy.module("agy_hooks")
    elsewhere = w.root / ".tmp/elsewhere.settings.json"
    hooks.write_settings(w.ax, elsewhere)  # right bytes, recorded, but not in the policy dir
    cmd = agy.build_command(w.worker, w.root / "brief.md", False, elsewhere)
    record(w)
    error, started = launch(w, monkeypatch, cmd)
    assert "outside this launch's policy directory" in str(error) and started == []


def test_unrecorded_file_in_the_policy_directory_is_refused(agy_world, monkeypatch):
    w = agy_world
    hooks = agy.module("agy_hooks")
    policy = hooks.prepare(w.worker)
    planted = policy.parent / ("f" * 32 + ".settings.json")
    planted.write_text(hooks.settings_text(w.ax), encoding="utf8")
    cmd = agy.build_command(w.worker, w.root / "brief.md", False, planted)
    record(w)
    error, started = launch(w, monkeypatch, cmd)
    assert "was not written by this host" in str(error) and started == []


def test_discard_removes_the_file_and_its_record(agy_world):
    w = agy_world
    hooks = agy.module("agy_hooks")
    settings_file = hooks.settings_path(hooks.prepare(w.worker))
    hooks.discard_settings(settings_file)
    hooks.discard_settings(settings_file)  # idempotent
    assert not settings_file.exists() and hooks.written_key(settings_file) not in hooks.WRITTEN


def test_settings_file_is_exclusive_and_shares_the_policy_lifecycle_location(agy_world):
    w = agy_world
    policy = agy.module("agy_hooks").prepare(w.worker)
    settings_file = agy.module("agy_hooks").settings_path(policy)
    assert (
        settings_file.parent == policy.parent
        and settings_file.name == policy.stem + ".settings.json"
    )
    # Exclusive create: a stale or planted file is never reused.
    with pytest.raises(FileExistsError), settings_file.open("x"):
        pass


@pytest.mark.parametrize(
    "part,command,wrapped,env,paths",
    [
        ("inner_argv", ["x", "a" * 32765], ["x", "a"], {}, {}),
        ("argv", ["x"], ["p", "x", "a" * 32765], {}, {}),
        ("env_var", ["x"], ["x"], {"K": "v" * 32765}, {}),
        ("env", ["x"], ["x"], {f"K{i}": "v" * 1000 for i in range(33)}, {}),
        ("path", ["x"], ["x"], {}, {"cwd": "C:/" + "a" * 257}),
    ],
)
def test_each_oversize_part_is_refused_with_its_code(part, command, wrapped, env, paths):
    with pytest.raises(ValueError, match=f"^AGY_LAUNCH_LIMIT:{part}:"):
        agy.check_launch_limits(command, wrapped, env, paths)


def test_values_exactly_at_the_limits_pass_and_the_refusal_never_prints_a_value():
    agy.check_launch_limits(["x", "a" * 32764], ["x", "a" * 32764], {}, {"cwd": "C:/" + "a" * 256})
    agy.check_launch_limits(["x"], ["x"], {f"K{i}": "v" * 1000 for i in range(30)}, {})
    with pytest.raises(ValueError) as caught:
        agy.check_launch_limits(["x"], ["x"], {"SECRETNAME": "topsecretvalue" * 3000}, {})
    assert "topsecretvalue" not in str(caught.value) and "SECRETNAME" in str(caught.value)
