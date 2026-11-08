"""PM extra-catalogue regressions; failing cases block candidate adoption.

All paths and receipts are owned synthetic fixtures. No Git or ACL process runs.
"""

from __future__ import annotations

import io
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import pytest
from test_agy_hooks import command_world as command_world
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher
from test_worktree_acl import acl_world as acl_world

import worktree_acl as acl


def test_reciprocal_gitdir_verification_rejects_forged_or_foreign_worktree(acl_world):
    root, wt, cfg, _calls, run = acl_world
    # A forged listing alone must not authorize an ACL operation.
    (wt / ".git").unlink()
    assert not (wt / ".git").exists()
    with pytest.raises(ValueError):
        acl.registered(root, wt, cfg, run)


def test_hooks_json_changed_during_turn_fails_the_turn(agy_world):
    w = agy_world
    host = agy.module("agy_hooks")
    policy = host.prepare(w.worker)
    receipts = policy.with_suffix(".receipts")
    receipts.mkdir()
    (receipts / "synthetic.json").write_text(
        json.dumps(
            {
                "launch": policy.stem,
                "tool": "read_file",
                "decision": "allow",
                "input_sha256": "a" * 64,
            }
        ),
        encoding="utf8",
    )
    (w.cwd / ".agents/hooks.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError):
        host.read_receipts(w.worker, policy)


def test_malformed_stdin_returns_deny_and_measured_exit(agy_world, monkeypatch, capsys):
    w = agy_world
    policy = agy.module("agy_hooks").prepare(w.worker)
    monkeypatch.setattr(guard, "HOST", w.root / "tools/agent-workflow")
    monkeypatch.setattr(guard.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"{")))
    actual = guard.main(["--policy", str(policy), "--deny-exit", "7"])
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"
    # Sister-host measured exit, not a live observation on this host.
    assert actual == 7


def test_short_name_alias_to_protected_directory_denied(agy_world):
    with pytest.raises(ValueError):
        guard.path_target(str(agy_world.cwd / "SECRE~1/x"), agy_world.ax, False)


def test_denial_exit_override_changes_hook_and_malformed_input(agy_world, monkeypatch, capsys):
    w = agy_world
    w.cfg["runtime"]["hooks"]["deny_exit_code"] = 9
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    w.ax = agy.resolve_worker(w.cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})
    w.worker["agy"] = w.ax
    host = agy.module("agy_hooks")
    policy = host.prepare(w.worker)
    assert "--deny-exit 9" in (w.cwd / ".agents/hooks.json").read_text("utf8")
    monkeypatch.setattr(guard, "HOST", w.root / "tools/agent-workflow")
    monkeypatch.setattr(guard.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"{")))
    assert guard.main(["--policy", str(policy), "--deny-exit", "9"]) == 9
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"


@pytest.mark.parametrize("kind", ["foreign", "reverse"])
def test_reciprocal_gitdir_foreign_and_reverse_mismatch(acl_world, kind):
    root, wt, cfg, _calls, run = acl_world
    if kind == "foreign":
        (wt / ".git").write_text("gitdir: " + str(wt.parent), encoding="utf8")
    else:
        (root / ".git/worktrees/worker/gitdir").write_text(str(root / "wrong"), encoding="utf8")
    with pytest.raises(ValueError):
        acl.registered(root, wt, cfg, run)


def test_junction_created_during_turn_blocks_reset_and_refuses(acl_world, monkeypatch):
    root, wt, cfg, calls, run = acl_world
    # Admission happened first; the reparse point appears only before teardown.
    acl.registered(root, wt, cfg, run)
    sentinel = wt / "new-junction"
    sentinel.mkdir()
    original = Path.lstat

    def lstat(path):
        if path == sentinel:
            return SimpleNamespace(
                st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
        return original(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ValueError, match="reparse"):
        acl.check(root, wt, cfg, after=True, runner=run, platform="win32")
    assert not any(call[0] == cfg["icacls_command"] for call in calls)


@pytest.mark.parametrize("tool", ["read_file", "write_file", "edit_file", "run_command"])
def test_every_admitted_tool_has_a_closed_schema_or_denies(agy_world, tool):
    schema = agy_world.cfg["runtime"]["tool_schemas"][tool]
    assert schema["required"]
    with pytest.raises(ValueError, match="argument shape"):
        guard.decide({"toolCall": {"name": tool, "args": {}}}, agy_world.ax)


def test_wrapper_stems_and_tool_classes_come_from_profile(command_world):
    w = command_world
    w.cfg["runtime"]["command_policy"] = {
        "interpreter_stems": ["alternate-python"],
        "forbidden_stems": ["alternate-agent"],
        "allowed_tool_classes": ["read"],
    }
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    ax = agy.resolve_worker(w.cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})
    for line in ["alternate-agent -p x", "alternate-python -B alternate-agent.py x"]:
        with pytest.raises(ValueError, match="nested"):
            guard.command_check(line, ax)
    with pytest.raises(ValueError, match="class is disabled"):
        guard.decide({"toolCall": {"name": "write_file", "args": {}}}, ax)
    assert (
        guard.decide(
            {"toolCall": {"name": "read_file", "args": {"AbsolutePath": str(w.cwd / "README.md")}}},
            ax,
        )["decision"]
        == "allow"
    )


@pytest.mark.parametrize("name", [".secrets.", ".secrets ", "x::$DATA"])
def test_trailing_dot_and_ntfs_stream_specifier_denied(agy_world, name):
    with pytest.raises(ValueError):
        guard.path_target(str(agy_world.cwd / name), agy_world.ax, False)


@pytest.mark.parametrize("args", [None, [], {"AbsolutePath": "x", "unmeasured": "x"}])
def test_malformed_args_shape_or_unknown_keys_deny(agy_world, args):
    with pytest.raises(ValueError):
        guard.decide({"toolCall": {"name": "read_file", "args": args}}, agy_world.ax)


def test_reset_waits_for_full_tree_exit(launcher):
    """Parent-only wait is not evidence that its owned descendants exited."""
    w = launcher

    from test_owned_process_tree import Group, Process, tree

    proc, group = Process(w.events), Group(w.events, stuck=True)
    observed = []

    def factory(worker, directory, python, wrapper, identity):
        w.controller = tree.OwnedTree(
            worker,
            directory,
            python,
            wrapper,
            identity,
            platform="win32",
            job_factory=lambda: group,
        )
        return w.controller

    def still_has_descendants(group, deadline, poll):
        observed.append(group.active())
        raise tree.TreeError("synthetic descendant still alive")

    w.monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    w.monkeypatch.setattr(tree, "factory", factory)
    w.monkeypatch.setattr(tree, "wait_empty", still_has_descendants)
    w.monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **kw: proc)
    w.monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    try:
        assert w.invoke(*w.start) == 1
        assert observed == [1]
        assert "acl-after" not in w.events
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)
